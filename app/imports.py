import io
import posixpath
import zipfile
from html.parser import HTMLParser
from xml.etree import ElementTree as ET
from . import config

class VisibleText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True); self.parts=[]; self.skip=0
    def handle_starttag(self,tag,attrs):
        if tag in ("script","style","head"): self.skip+=1
        if not self.skip and tag in ("p","div","section","h1","h2","h3","br","li"): self.parts.append("\n\n")
    def handle_endtag(self,tag):
        if tag in ("script","style","head"): self.skip=max(0,self.skip-1)
        if not self.skip and tag in ("p","div","section","li"): self.parts.append("\n\n")
    def handle_data(self,data):
        if not self.skip: self.parts.append(data)

def import_text(filename,data):
    if filename.lower().endswith(".txt"):
        return data.decode("utf-8-sig")
    if not filename.lower().endswith(".epub"): raise ValueError("Formats acceptés : TXT UTF-8 et EPUB.")
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        if len(z.infolist())>10000 or sum(i.file_size for i in z.infolist())>config.MAX_UPLOAD*5: raise ValueError("EPUB trop volumineux.")
        def xml(path):
            content=z.read(path)
            if b"<!DOCTYPE" in content.upper() or b"<!ENTITY" in content.upper(): raise ValueError("DTD interdite")
            return ET.fromstring(content)
        container=xml("META-INF/container.xml")
        opf=container.find(".//{*}rootfile").get("full-path")
        book=xml(opf); manifest={i.get("id"):i.get("href") for i in book.findall(".//{*}manifest/{*}item")}
        parts=[]; length=0
        from urllib.parse import unquote
        for item in book.findall(".//{*}spine/{*}itemref"):
            href=manifest[item.get("idref")]
            path=posixpath.normpath(posixpath.join(posixpath.dirname(opf),unquote(href.split("#")[0])))
            parser=VisibleText(); parser.feed(z.read(path).decode("utf-8-sig"))
            result="".join(parser.parts); length+=len(result)
            if length>config.MAX_TEXT: raise ValueError("Texte trop long.")
            parts.append(result)
        return "\n\n".join(parts)
