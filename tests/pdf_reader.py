"""Independent bounded PDF test reader: classic xref, direct lengths, paths and forms.

This is an assertion helper for original fixtures, not a general PDF importer.
External consumer verification additionally checks these files outside the engine.
"""
import base64
import re
import zlib


class Ref(int): pass
class Name(str): pass


TOKEN = re.compile(rb'\s+|%[^\r\n]*|<<|>>|<[0-9a-fA-F]*>|\[|\]|/[^\s<>\[\]()/]+|\([^()]*\)|[^\s<>\[\]()/]+')


def parse(data):
    tokens = [v for v in TOKEN.findall(data) if not v.isspace() and not v.startswith(b'%')]
    at = 0
    def value():
        nonlocal at
        token=tokens[at];at+=1
        if token==b'<<':
            result={}
            while tokens[at]!=b'>>':
                key=value();assert isinstance(key,Name) and key not in result
                result[key]=value()
            at+=1;return result
        if token==b'[':
            result=[]
            while tokens[at]!=b']':result.append(value())
            at+=1;return result
        if token.startswith(b'/'):return Name(token[1:].decode())
        if token.startswith(b'<'):return bytes.fromhex(token[1:-1].decode())
        if token.startswith(b'('):return token[1:-1].decode()
        if token in (b'true',b'false'):return token==b'true'
        if token==b'null':return None
        assert re.fullmatch(rb'[+-]?(?:\d+(?:\.\d*)?|\.\d+)',token),token
        n=float(token) if b'.' in token else int(token)
        if tokens[at:at+2]==[b'0',b'R']:at+=2;return Ref(n)
        return n
    result=value();assert at==len(tokens),(tokens[at:],data)
    return result


def multiply(a,b):
    return [a[0]*b[0]+a[2]*b[1],a[1]*b[0]+a[3]*b[1],
        a[0]*b[2]+a[2]*b[3],a[1]*b[2]+a[3]*b[3],
        a[0]*b[4]+a[2]*b[5]+a[4],a[1]*b[4]+a[3]*b[5]+a[5]]


def point(m,p):return [m[0]*p[0]+m[2]*p[1]+m[4],m[1]*p[0]+m[3]*p[1]+m[5]]


class Pdf:
    def __init__(self,artifact):
        self.data=base64.b64decode(artifact['data']) if isinstance(artifact,dict) else artifact
        assert self.data.startswith((b'%PDF-1.7\n', b'%PDF-2.0\n'))
        match=re.search(rb'startxref\n(\d+)\n%%EOF\n$',self.data);assert match
        start=int(match[1]);tail=self.data[start:]
        header=re.match(rb'xref\n0 (\d+)\n',tail);assert header
        count=int(header[1]);rows=tail[header.end():header.end()+20*count]
        assert rows[:20]==b'0000000000 65535 f \n'
        trailer=tail[header.end()+20*count:];assert trailer.startswith(b'trailer\n')
        self.trailer=parse(trailer[8:trailer.index(b'\nstartxref')]);assert self.trailer['Size']==count
        offsets=[int(rows[n*20:n*20+10]) for n in range(1,count)]+[start]
        assert offsets==sorted(set(offsets))
        self.objects={};self.streams={}
        remaining=32*1024*1024
        for n,(lo,hi) in enumerate(zip(offsets,offsets[1:]),1):
            chunk=self.data[lo:hi];prefix=f'{n} 0 obj\n'.encode()
            assert chunk.startswith(prefix) and chunk.endswith(b'\nendobj\n')
            body=chunk[len(prefix):-8]
            if b'\nstream\n' in body:
                head,stream=body.split(b'\nstream\n',1);obj=parse(head)
                length=obj['Length'];assert len(stream)==length+10 and stream[length:]==b'\nendstream'
                decoded=stream[:length]
                if 'Filter' in obj:
                    if obj['Filter']!='FlateDecode' or obj.get('DecodeParms') is not None:
                        raise ValueError('Unsupported PDF stream filter or predictor')
                    decoder=zlib.decompressobj()
                    decoded=decoder.decompress(decoded,remaining+1)
                    if not decoder.eof or decoder.unused_data or decoder.unconsumed_tail:
                        raise ValueError('Incomplete, oversized or trailing Flate data')
                if len(decoded)>remaining:
                    raise ValueError('PDF streams exceed the decoded byte budget')
                remaining-=len(decoded)
                self.streams[n]=decoded
            else:obj=parse(body)
            self.objects[n]=obj
        self.catalog=self.get(self.trailer['Root']);assert self.catalog['Type']=='Catalog'
        tree=self.get(self.catalog['Pages']);assert tree['Type']=='Pages'
        self.pages=[self.get(r) for r in tree['Kids']];assert len(self.pages)==tree['Count']
        for page in self.pages:assert page['Type']=='Page' and page['Parent']==self.catalog['Pages']
        def refs(v):
            if isinstance(v,Ref):assert v in self.objects
            elif isinstance(v,dict):
                for child in v.values():refs(child)
            elif isinstance(v,list):
                for child in v:refs(child)
        for obj in self.objects.values():refs(obj)

    def get(self,ref):assert isinstance(ref,Ref);return self.objects[ref]

    def text_glyphs(self,page=0):
        """Resolve painted text through the page's actual forms, fonts and ToUnicode maps."""
        p=self.pages[page]
        result=[]
        mappings={}
        def visit(ref,resources,matrix,active):
            assert ref not in active
            args=[]; stack=[]; font=None; tm=None
            for token in self.streams[ref].split():
                if re.fullmatch(rb'[+-]?(?:\d+(?:\.\d*)?|\.\d+)',token):
                    args.append(float(token));continue
                if token.startswith(b'/') or re.fullmatch(rb'<[0-9A-Fa-f]+>',token):
                    args.append(token);continue
                if token==b'q':stack.append(matrix[:])
                elif token==b'Q':matrix=stack.pop()
                elif token==b'cm':matrix=multiply(matrix,args)
                elif token==b'Do':
                    child=resources['XObject'][args[-1][1:].decode()]
                    obj=self.get(child)
                    if obj['Subtype']=='Form':
                        visit(child,obj['Resources'],multiply(matrix,obj.get('Matrix',[1,0,0,1,0,0])),active|{ref})
                elif token==b'Tf':
                    font=resources['Font'][args[-2][1:].decode()]
                elif token==b'Tm':tm=multiply(matrix,args)
                elif token==b'Tj':
                    if font not in mappings:
                        data=self.streams[self.get(font)['ToUnicode']]
                        pairs=[]
                        for group in re.findall(rb'\bbeginbfchar\b(.*?)\bendbfchar\b',data,re.S):
                            pairs.extend(re.findall(rb'<([0-9A-F]+)>\s*<([0-9A-F]+)>',group))
                        mappings[font]={code:bytes.fromhex(value.decode()).decode('utf-16be') for code,value in pairs}
                    result.append((mappings[font][args[-1][1:-1]],tm))
                args=[]
        visit(p['Contents'],p['Resources'],[1,0,0,1,0,0],set())
        return result

    def paths(self,page=0):
        """Flatten invoked forms to painted paths in top-left logical coordinates."""
        p=self.pages[page];media=p['MediaBox'];height=media[3]
        result=[]
        def visit(data,resources,matrix,opacity,active):
            args=[];path=[];stack=[];color=None;space=None;alpha=1
            pen=dict(color=None,alpha=1,width=1,cap=0,join=0,miter=10)
            for token in data.split():
                if re.fullmatch(rb'[+-]?(?:\d+(?:\.\d*)?|\.\d+)',token):args.append(float(token));continue
                if token.startswith(b'/'):args.append(token[1:].decode());continue
                if token==b'q':stack.append((matrix[:],color,space,alpha,pen.copy()))
                elif token==b'Q':matrix,color,space,alpha,pen=stack.pop()
                elif token==b'cm':matrix=multiply(matrix,args)
                elif token==b'rg':color=args[:];space=None
                elif token in (b'RG', b'K'):pen['color']=args[:]
                elif token in (b'w', b'J', b'j', b'M'):
                    key = {b'w':'width', b'J':'cap', b'j':'join', b'M':'miter'}[token]
                    pen[key] = args[0]
                elif token==b'cs':space=resources['ColorSpace'][args[0]]
                elif token==b'scn':
                    assert space[0]=='Indexed' and space[2]==0 and args==[0] and len(space[3])==3
                    color=[v/255 for v in space[3]]
                elif token==b'gs':
                    gs = self.get(resources['ExtGState'][args[0]])
                    alpha = gs.get('ca',alpha)
                    pen['alpha'] = gs.get('CA',pen['alpha'])
                elif token in (b'm',b'l',b'c'):path.append((token.decode(),[point(matrix,args[i:i+2]) for i in range(0,len(args),2)]))
                elif token==b'h':path.append(('h',[]))
                elif token==b'n':path=[]
                elif token==b'S':
                    result.append(dict(pen, path=path, matrix=matrix[:],
                                       alpha=opacity*pen['alpha'], rule='S'))
                    path=[]
                elif token in (b'f',b'f*'):
                    result.append(dict(path=path,color=color,alpha=opacity*alpha,rule=token.decode()));path=[]
                elif token==b'Do':
                    ref=resources['XObject'][args[0]];obj=self.get(ref)
                    if obj['Subtype']=='Form':
                        assert ref not in active
                        visit(self.streams[ref],obj['Resources'],matrix,opacity*alpha,active|{ref})
                else:assert token in (b'W',b'W*',b'sh'),token
                args=[]
            assert not args and not stack
        visit(self.streams[p['Contents']],p['Resources'],[1,0,0,1,0,0],1,set())
        for entry in result:
            for _,points in entry['path']:
                for v in points:v[1]=height-v[1]
        return result
