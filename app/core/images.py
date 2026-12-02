from io import BytesIO
import warnings
from app.core.errors import AuthError

MAX_IMAGE_BYTES=10*1024*1024


def sanitize_image(content: bytes,content_type: str,extension: str) -> bytes:
    if not content or len(content)>MAX_IMAGE_BYTES:
        raise AuthError("IMAGE_INVALID","La imagen admite como máximo 10 MiB.",status_code=422)
    formats={"jpg":("JPEG","image/jpeg"),"jpeg":("JPEG","image/jpeg"),"png":("PNG","image/png"),"webp":("WEBP","image/webp")}
    if extension not in formats or content_type!=formats[extension][1]:
        raise AuthError("IMAGE_INVALID","Usa JPEG, PNG o WebP con extensión y MIME coincidentes.",status_code=422)
    try:
        from PIL import Image,ImageOps
    except ImportError:
        raise AuthError("IMAGE_UNAVAILABLE","El procesamiento seguro de imágenes no está disponible.",status_code=503) from None
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error",Image.DecompressionBombWarning)
            image=Image.open(BytesIO(content))
            if image.format!=formats[extension][0] or image.width*image.height>20_000_000 or getattr(image,"n_frames",1)!=1:
                raise ValueError("Unsupported image")
            image.verify()
            with Image.open(BytesIO(content)) as source:
                source.load()
                oriented=ImageOps.exif_transpose(source)
                # New pixel-only image strips EXIF, ICC, text, GPS and filenames.
                mode="RGBA" if "A" in oriented.getbands() else "RGB"
                clean=Image.frombytes(mode,oriented.size,oriented.convert(mode).tobytes())
                output=BytesIO();clean.save(output,format="PNG")
        result=output.getvalue()
        if len(result)>MAX_IMAGE_BYTES:
            raise ValueError("Encoded image too large")
        return result
    except (ValueError,OSError,SyntaxError,Image.DecompressionBombError,Image.DecompressionBombWarning):
        raise AuthError("IMAGE_INVALID","La imagen no pudo validarse o excede los límites seguros.",status_code=422) from None
