"""Include dependency license files actually provided with the build installs."""
from importlib.metadata import distributions
from pathlib import Path
import re
import shutil
import sys

def main(destination):
    root=Path(destination)
    root.mkdir(parents=True,exist_ok=True)
    rows=["Build environment package notices; tools may be listed even if not bundled.",""]
    for dist in sorted(distributions(),key=lambda d:(d.metadata["Name"] or "").lower()):
        name=dist.metadata["Name"] or "unknown"
        version=dist.version
        safe=re.sub(r"[^A-Za-z0-9_.-]","_",name+"-"+version)
        target=root/safe
        copied=0
        for f in dist.files or []:
            label=Path(str(f)).name.lower()
            if not (label.startswith(("license","copying","notice")) or label=="copyright"):
                continue
            path=Path(dist.locate_file(f))
            if not path.is_file() or path.stat().st_size>2_000_000:
                continue
            target.mkdir(exist_ok=True)
            copied+=1
            shutil.copyfile(path,target/(str(copied)+"-"+Path(str(f)).name))
        rows.append(f"{name} {version}: {copied} provided notice/license files")
    for filename in ("LICENSE.txt","LICENSE"):
        p=Path(sys.base_prefix)/filename
        if p.is_file():
            shutil.copyfile(p,root/"Python-runtime-license.txt")
            break
    (root/"INDEX.txt").write_text("\n".join(rows)+"\n",encoding="utf-8")
if __name__=="__main__":
    main(sys.argv[1])
