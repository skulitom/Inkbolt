EPS_HEADER = b"%!PS-Adobe-3.0 EPSF-3.0"


def eps(program, bounds=b'0 0 16 12', extra=b''):
    return (EPS_HEADER + b'\n%%BoundingBox: ' + bounds + b'\n' + extra
            + b'%%EndComments\n' + program + b'\n%%EOF\n')
