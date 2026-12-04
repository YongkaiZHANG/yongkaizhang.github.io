"""Build the download from original Python, result data, and generated figures."""
from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

root=Path(__file__).parent
old=root.parent/'research002'
inputs=sorted([*root.glob('*.py'),*root.glob('*.md'),*root.glob('*.json'),root/'requirements.txt',
               *root.glob('figures/*.svg'),*(old/name for name in ('__init__.py','circuit.py','mesh.py','reference.py',
                                 'search.py','certify.py','fixtures.json','results.json','README.md')),
               *root.parent.glob('licenses/*.txt')])
with ZipFile(root/'research003-source.zip','w',compression=ZIP_DEFLATED,compresslevel=9) as output:
    for source in inputs:
        entry=ZipInfo(str(source.relative_to(root.parent)),date_time=(2026,12,4,0,0,0))
        output.writestr(entry,source.read_bytes(),compress_type=ZIP_DEFLATED,compresslevel=9)
