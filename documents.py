import io
import docx
import fitz
import pytesseract
from PIL import Image, ImageOps

def ocr(data):
    img = ImageOps.exif_transpose(Image.open(io.BytesIO(data)))
    return pytesseract.image_to_string(ImageOps.grayscale(img))

def extract_text(name, data):
    ext = name.lower().rsplit(".", 1)[-1]
    if ext == "pdf":
        pages = []
        with fitz.open(stream=data, filetype="pdf") as pdf:
            for page in pdf:
                text = page.get_text(sort=True)
                if len(text.strip()) < 30:  # scanned page
                    text = ocr(page.get_pixmap(dpi=250).tobytes("png"))
                pages.append(text)
        return "\n".join(pages)
    if ext == "docx":
        d = docx.Document(io.BytesIO(data))
        rows = [" | ".join(c.text for c in r.cells) for t in d.tables for r in t.rows]
        return "\n".join([p.text for p in d.paragraphs] + rows)
    if ext in ("png", "jpg", "jpeg", "tif", "tiff", "bmp", "webp"):
        return ocr(data)
    return data.decode("utf-8", errors="ignore")
