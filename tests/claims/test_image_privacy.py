from io import BytesIO
import pytest
from PIL import Image
from app.core.errors import AuthError
from app.core.images import sanitize_image


def test_image_reencoding_removes_exif_and_all_text_metadata():
    from PIL.PngImagePlugin import PngInfo
    image=Image.new("RGB",(2,2),"red")
    metadata=PngInfo();metadata.add_text("Comment","Synthetic private metadata")
    stream=BytesIO();image.save(stream,format="PNG",pnginfo=metadata)
    cleaned=sanitize_image(stream.getvalue(),"image/png","png")
    assert b"Synthetic private metadata" not in cleaned
    with Image.open(BytesIO(cleaned)) as result:
        assert not result.info and not result.getexif()


@pytest.mark.parametrize("content,mime,extension",[(b"not image","image/png","png"),(b"<svg/>","image/svg+xml","svg")])
def test_non_images_and_misleading_formats_are_rejected(content,mime,extension):
    with pytest.raises(AuthError):sanitize_image(content,mime,extension)


def test_jpeg_exif_is_not_preserved():
    image=Image.new("RGB",(2,2),"green")
    exif=Image.Exif();exif[270]="Synthetic private description"
    stream=BytesIO();image.save(stream,format="JPEG",exif=exif)
    cleaned=sanitize_image(stream.getvalue(),"image/jpeg","jpg")
    with Image.open(BytesIO(cleaned)) as result:assert not result.getexif() and not result.info
    assert b"Synthetic private description" not in cleaned
