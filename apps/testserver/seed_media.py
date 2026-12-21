"""Makes a small, made-up library for a throwaway Trove server."""
import subprocess, sys, zipfile, io
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from PIL import Image, ImageDraw
M = Path(__import__("os").environ.get("TROVE_TEST_HOME") or Path(__file__).resolve().parent) / "media"

def img(text, w, h, color):
    im = Image.new("RGB", (w, h), color); d = ImageDraw.Draw(im)
    d.rectangle((30, 30, w-30, h-30), outline="white", width=6)
    d.text((60, 80), text, fill="white", font_size=52)
    b = io.BytesIO(); im.save(b, "JPEG", quality=80); return b.getvalue()

def epub(path, title, author, color, chapters=6):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        z.writestr("mimetype", "application/epub+zip", zipfile.ZIP_STORED)
        z.writestr("META-INF/container.xml", '<?xml version="1.0"?><container version="1.0" xmlns="urn:oasis:names:tc:opendocument:xmlns:container"><rootfiles><rootfile full-path="OEBPS/c.opf" media-type="application/oebps-package+xml"/></rootfiles></container>')
        man = "".join(f'<item id="c{i}" href="c{i}.xhtml" media-type="application/xhtml+xml"/>' for i in range(1, chapters+1))
        sp = "".join(f'<itemref idref="c{i}"/>' for i in range(1, chapters+1))
        z.writestr("OEBPS/c.opf", f'<?xml version="1.0"?><package xmlns="http://www.idpf.org/2007/opf" version="3.0" unique-identifier="id"><metadata xmlns:dc="http://purl.org/dc/elements/1.1/"><dc:identifier id="id">urn:{title}</dc:identifier><dc:title>{title}</dc:title><dc:creator>{author}</dc:creator><dc:language>en</dc:language><dc:description>A sample book about {title.lower()}.</dc:description><meta name="cover" content="cov"/></metadata><manifest><item id="nav" href="nav.xhtml" media-type="application/xhtml+xml" properties="nav"/><item id="cov" href="cover.jpg" media-type="image/jpeg" properties="cover-image"/>{man}</manifest><spine>{sp}</spine></package>')
        z.writestr("OEBPS/nav.xhtml", '<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml" xmlns:epub="http://www.idpf.org/2007/ops"><head><title>n</title></head><body><nav epub:type="toc"><ol>' + "".join(f'<li><a href="c{i}.xhtml">Chapter {i}</a></li>' for i in range(1, chapters+1)) + '</ol></nav></body></html>')
        z.writestr("OEBPS/cover.jpg", img(title, 800, 1200, color))
        for i in range(1, chapters+1):
            body = "".join(f"<p>Paragraph {p} of chapter {i}. The harbour lights went out one by one, and the keeper wrote each of them down in the long blue ledger before going to bed.</p>" for p in range(40))
            z.writestr(f"OEBPS/c{i}.xhtml", f'<?xml version="1.0"?><html xmlns="http://www.w3.org/1999/xhtml"><head><title>Chapter {i}</title></head><body><h1>Chapter {i}</h1>{body}</body></html>')

def cbz(path, name, pages, color, h=1500):
    path.parent.mkdir(parents=True, exist_ok=True)
    with zipfile.ZipFile(path, "w") as z:
        for p in range(pages): z.writestr(f"{p:03}.jpg", img(f"{name}  p{p+1}", 1000, h, color))

def m4b(path, title, author, secs=90):
    path.parent.mkdir(parents=True, exist_ok=True)
    meta = path.with_suffix(".txt")
    meta.write_text(f";FFMETADATA1\ntitle={title}\nartist={author}\nalbum={title}\n" + "".join(f"[CHAPTER]\nTIMEBASE=1/1\nSTART={s}\nEND={s+30}\ntitle=Chapter {s//30+1}\n" for s in range(0, secs, 30)))
    subprocess.run(["ffmpeg","-v","error","-y","-f","lavfi","-i",f"sine=frequency=330:duration={secs}","-i",str(meta),"-map_metadata","1","-c:a","aac","-b:a","48k","-f","mp4",str(path)], check=True)
    meta.unlink()

jobs = []
with ThreadPoolExecutor(4) as ex:
    for t,a,c in [("The Harbour Ledger","Ines Calloway","#27496d"),("Paper Lanterns","Tomas Reyl","#7d3c4a"),("A Quiet Orbit","Mae Lindqvist","#3b3355"),("Salt and Copper","Ines Calloway","#4f6d3a")]:
        jobs.append(ex.submit(epub, M/"books"/a/t/f"{t}.epub", t, a, c))
    for s,c in [("Moth Knight","#5a3d7a"),("Tidal City","#1f6f78")]:
        for n in range(1,5): jobs.append(ex.submit(cbz, M/"comics"/s/f"{s} Ch. {n:03}.cbz", f"{s} {n}", 8, c))
    jobs.append(ex.submit(m4b, M/"audiobooks"/"Ines Calloway"/"The Harbour Ledger"/"The Harbour Ledger.m4b", "The Harbour Ledger", "Ines Calloway"))
    for i in (1,2): jobs.append(ex.submit(m4b, M/"audiobooks"/"Tomas Reyl"/"Paper Lanterns"/f"{i:02} Part {i}.m4b", f"Part {i}", "Tomas Reyl", 60))
for j in jobs: j.result()
from PIL import Image as I
I.open(io.BytesIO(img("PDF sample",1000,1400,"#444"))).save(M/"books"/"Field Notes.pdf", save_all=True, append_images=[I.open(io.BytesIO(img(f"PDF page {n}",1000,1400,"#444"))) for n in range(2,6)])
print("ok", sum(1 for f in M.rglob("*") if f.is_file()), "files")
