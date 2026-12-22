"""One static image in, one metadata-free WebP out."""
import sys
import pyvips

MAX_IMAGE_BYTES = 8 * 1024 * 1024


def sanitize_image(content):
    if len(content) > MAX_IMAGE_BYTES:
        raise ValueError('invalid image')
    try:
        # Use only explicit codecs. Do not enable other libvips format loaders.
        if content.startswith(b'\x89PNG\r\n\x1a\n'):
            # Reject animated PNG even if the PNG decoder sees only frame one.
            offset = 8
            while offset + 12 <= len(content):
                chunk = content[offset+4:offset+8]
                if chunk == b'acTL':
                    raise ValueError('invalid image')
                if chunk == b'IDAT':
                    break
                offset += 12 + int.from_bytes(content[offset:offset+4], 'big')
            loader = pyvips.Image.pngload_buffer
        elif content.startswith(b'\xff\xd8\xff'):
            loader = pyvips.Image.jpegload_buffer
        elif content.startswith(b'RIFF') and content[8:12] == b'WEBP':
            loader = pyvips.Image.webpload_buffer
        else:
            raise ValueError('unsupported image')
        if content[8:12] == b'WEBP' and content[12:16] == b'VP8X' and len(content) > 20 and content[20] & 2:
            raise ValueError('animated WebP')
        image = loader(content, access='sequential', fail_on='error')
        if image.width * image.height > 16_000_000 or (
                image.get_typeof('n-pages') and image.get('n-pages') != 1):
            raise ValueError('invalid image')
        clean = image.autorot().colourspace('srgb')
        return clean.webpsave_buffer(Q=92, effort=4, keep='none')
    except (pyvips.Error, ValueError, OSError):
        raise ValueError('invalid image')


if __name__ == '__main__' and sys.argv[1:] == ['--check']:
    sample = pyvips.Image.black(2, 2, bands=3).pngsave_buffer()
    if sanitize_image(sample)[8:12] != b'WEBP':
        sys.exit(1)
elif __name__ == '__main__':
    try:
        sys.stdout.buffer.write(sanitize_image(sys.stdin.buffer.read(MAX_IMAGE_BYTES + 1)))
    except ValueError:
        sys.exit(42)
