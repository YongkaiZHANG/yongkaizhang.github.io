"""Package the frozen synthetic study and reproducible sources for download."""

from pathlib import Path
from zipfile import ZIP_DEFLATED, ZipFile, ZipInfo

ROOT = Path(__file__).parent
FILES = ('__init__.py','circuit.py','mesh.py','search.py','reference.py','certify.py',
         'run.py','plot.py','test_research002.py','fixtures.json','requirements.txt',
         'results.json','METHOD.md','LITERATURE.md','PROTOCOL.md','README.md','references.bib')


def build():
    files = [*((ROOT/name,'research002/'+name) for name in FILES),
             *((figure,'research002/figures/'+figure.name) for figure in sorted((ROOT/'figures').glob('*.svg'))),
             *((license_file,'licenses/'+license_file.name) for license_file in sorted((ROOT.parent/'licenses').glob('*.txt')))]
    with ZipFile(ROOT/'research002-source.zip','w',compression=ZIP_DEFLATED,compresslevel=9) as bundle:
        for path,name in files:
            entry = ZipInfo(name,date_time=(2026,12,4,0,0,0))
            bundle.writestr(entry,path.read_bytes(),compress_type=ZIP_DEFLATED,compresslevel=9)


if __name__ == '__main__':
    build()
