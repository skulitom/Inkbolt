//! Self-contained calibrated palettes. Keep indices separate from display
//! pixels: two distinct ink recipes can convert to the same sRGB triplet.
use super::*;
use crate::profiles::{
    Intent, Profile,
    device::{Connection, Endpoint, Space, Untagged},
};
use base64::engine::general_purpose::STANDARD;
use flate2::{Compression, Decompress, FlushDecompress, Status, write::ZlibEncoder};

#[derive(Clone, Debug, Deserialize, Serialize, JsonSchema, PartialEq)]
#[serde(deny_unknown_fields)]
pub struct Indexed {
    pub encoding: Endpoint,
    pub lookup_hex: String,
    /// Zlib-compressed pairs of decoded palette index and straight alpha.
    pub data_base64: String,
}

impl Indexed {
    pub(crate) fn from_samples(
        [width, height]: [u32; 2],
        encoding: Endpoint,
        lookup: &[u8],
        samples: &[u8],
    ) -> Result<ImageAsset, Error> {
        let mut encoder = ZlibEncoder::new(Vec::new(), Compression::fast());
        encoder.write_all(samples).map_err(|_| io_error())?;
        let data = Self {
            encoding,
            lookup_hex: render::hex(lookup),
            data_base64: STANDARD.encode(encoder.finish().map_err(|_| io_error())?),
        };
        let provenance = data.provenance(width, height)?;
        let rgba = data.expand(samples)?;
        Ok(ImageAsset {
            width,
            height,
            sha256: identity(width, height, &rgba),
            storage: Storage::Indexed(data),
            provenance: Some(provenance),
        })
    }

    pub(crate) fn encoded_len(&self) -> usize {
        let profile = match &self.encoding.profile {
            Some(Profile::Icc { data }) => data.len(),
            _ => 0,
        };
        self.data_base64.len() + self.lookup_hex.len() + profile
    }

    fn provenance(&self, width: u32, height: u32) -> Result<Provenance, Error> {
        let channels = self.encoding.space.channels();
        if !matches!(self.encoding.profile, Some(Profile::Icc { .. }))
            || self.encoding.space == Space::Lab
            || self.encoding.untagged != Untagged::Reject
            || self.lookup_hex.is_empty()
            || !self.lookup_hex.len().is_multiple_of(2 * channels)
            || self.lookup_hex.len() > 256 * 2 * channels
            || !self.lookup_hex.bytes().all(|c| c.is_ascii_hexdigit())
        {
            return Err(invalid(
                "Expected one to 256 palette entries in a tagged gray, RGB or CMYK space",
            ));
        }
        if self.data_base64.len() as u64 > MAX_IMPORT_BYTES.div_ceil(3) * 4 {
            return Err(limit("Indexed image exceeds source byte limit"));
        }
        let profile = sha256(&self.encoding.bytes()?);
        let mut source = Sha256::new();
        source.update(b"INKINDEX1");
        source.update(width.to_le_bytes());
        source.update(height.to_le_bytes());
        source.update([channels as u8]);
        source.update(&profile);
        source.update((self.lookup_hex.len() as u32).to_le_bytes());
        source.update(&self.lookup_hex);
        source.update(&self.data_base64);
        Ok(Provenance {
            source_sha256: render::hex(&source.finalize()),
            source_profile_sha256: Some(profile),
            interpretation: Interpretation::ConvertedSrgb,
        })
    }

    pub(super) fn check_source(&self, asset: &ImageAsset) -> Result<(), Error> {
        if asset.provenance.as_ref() != Some(&self.provenance(asset.width, asset.height)?) {
            return Err(Error::new(
                "ASSET_CORRUPT",
                "Indexed image source identity mismatch",
            ));
        }
        Ok(())
    }

    fn samples(&self, width: u32, height: u32) -> Result<Vec<u8>, Error> {
        let bytes = STANDARD
            .decode(&self.data_base64)
            .map_err(|_| invalid("Indexed samples require canonical base64"))?;
        let len = dimensions(width, height)? as usize * 2;
        let mut samples = vec![0; len + 1];
        let mut decoder = Decompress::new(true);
        let result = decoder.decompress(&bytes, &mut samples, FlushDecompress::Finish);
        if !matches!(result, Ok(Status::StreamEnd))
            || decoder.total_in() != bytes.len() as u64
            || decoder.total_out() != len as u64
        {
            return Err(Error::new(
                "ASSET_CORRUPT",
                "Expected one complete indexed image plane",
            ));
        }
        samples.truncate(len);
        Ok(samples)
    }

    fn expand(&self, samples: &[u8]) -> Result<Vec<u8>, Error> {
        let transform = Connection::new(
            &self.encoding,
            &crate::swatches::device::display(),
            Intent::RelativeColorimetric,
        )?;
        let mut colors = Vec::new();
        for entry in render::unhex(&self.lookup_hex).chunks_exact(self.encoding.space.channels()) {
            let values: Vec<_> = entry.iter().map(|&v| f64::from(v) / 255.).collect();
            let rgb = transform.sample(&values)?.values;
            colors.push([0, 1, 2].map(|i| (rgb[i] * 255.).round() as u8));
        }
        let mut rgba = Vec::with_capacity(samples.len() * 2);
        for &[index, alpha] in samples.as_chunks::<2>().0 {
            let color = colors
                .get(usize::from(index))
                .ok_or_else(|| invalid("Image sample exceeds the palette"))?;
            rgba.extend_from_slice(color);
            rgba.push(alpha);
        }
        Ok(rgba)
    }

    pub(super) fn decode(&self, asset: &ImageAsset) -> Result<(Vec<u8>, Vec<u8>), Error> {
        let samples = self.samples(asset.width, asset.height)?;
        let rgba = self.expand(&samples)?;
        if identity(asset.width, asset.height, &rgba) != asset.sha256 {
            return Err(Error::new(
                "ASSET_CORRUPT",
                "Indexed image display identity mismatch",
            ));
        }
        Ok((rgba, samples))
    }
}
