"""将脚本以只读 ZIP 应用的形式附在已编译的 Windows 启动器后。"""
import sys,zipfile,shutil
from pathlib import Path
root=Path(__file__).resolve().parents[1]
def bundle(stub,exe):
    shared=root.parent/"bbc_shared"
    shutil.copyfile(stub,exe)
    with zipfile.ZipFile(exe,'a',zipfile.ZIP_DEFLATED) as z:
        for p in sorted(root.glob("*.py")):
            if p.name!="collect_refs.py": z.write(p,p.name)
        for p in sorted(shared.glob("*.py")):
            z.write(p,f"bbc_shared/{p.name}")
        for rel in ("overflow/full.png","overflow/enter.png"):
            z.write(shared/"assets"/rel,f"bbc_shared/assets/{rel}")
        for rel in ("native/webview.dll","native/NOTICE.txt","cn_signatures.json","samples/demo.csv","report.html","panel.html"):
            z.write(root/rel,rel)
if __name__=='__main__': bundle(*sys.argv[1:3])
