"""Install the prebuilt Windows demo assets using only the standard library."""
from pathlib import Path
from shutil import copyfileobj
from tempfile import NamedTemporaryFile
from zipfile import ZipFile

ROOT = Path(__file__).resolve().parent.parent
BUNDLE = ROOT / "demo-data" / "presentation-2026" / "ready-to-run.zip"
DATABASES = {
    "university.sqlite3": "data/presentation-bundled-2026.sqlite3",
    "college.sqlite3": "практика/программа/data/practice-bundled-2026.sqlite3",
}
FRONTENDS = {
    "university/": "frontend/dist",
    "college/": "практика/программа/frontend/dist-unified",
}


def install_file(archive, member, destination):
    destination.parent.mkdir(parents=True, exist_ok=True)
    with NamedTemporaryFile(dir=destination.parent, delete=False) as temporary:
        path = Path(temporary.name)
        try:
            with archive.open(member) as source:
                copyfileobj(source, temporary)
            temporary.close()
            path.replace(destination)
        finally:
            temporary.close()
            path.unlink(missing_ok=True)


def install(root=ROOT, bundle=BUNDLE):
    revision = str(bundle.stat().st_mtime_ns)
    with ZipFile(bundle) as archive:
        for member, relative in DATABASES.items():
            destination = root / relative
            if not destination.exists():
                install_file(archive, member, destination)
        for prefix, relative in FRONTENDS.items():
            directory = root / relative
            stamp = directory / ".demo-bundle"
            if (directory / "index.html").is_file() and stamp.is_file() and stamp.read_text() == revision:
                continue
            for member in archive.namelist():
                if member.startswith(prefix) and not member.endswith("/"):
                    relative_path = Path(member.removeprefix(prefix))
                    if relative_path.is_absolute() or ".." in relative_path.parts:
                        raise ValueError(f"Недопустимый путь в архиве: {member}")
                    install_file(archive, member, directory / relative_path)
            stamp.write_text(revision)


if __name__ == "__main__":
    install()
