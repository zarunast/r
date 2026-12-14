"""Единая точка входа для двух независимых контуров приёма."""
import argparse
from contextlib import AsyncExitStack, asynccontextmanager
from hashlib import sha256
from hmac import digest
from importlib import import_module
from importlib.util import module_from_spec, spec_from_file_location
import os
from pathlib import Path
import sys

from starlette.applications import Starlette
from starlette.responses import FileResponse, PlainTextResponse
from starlette.routing import Mount, Route

from .api import create_app as university_app

ROOT = Path(__file__).resolve().parent.parent
COLLEGE = ROOT / "практика" / "программа"
COLLEGE_PACKAGE = "bgtu_college_admissions"


def college_module(name):
    if COLLEGE_PACKAGE not in sys.modules:
        source = COLLEGE / "admissions"
        spec = spec_from_file_location(COLLEGE_PACKAGE, source / "__init__.py",
                                       submodule_search_locations=[str(source)])
        package = module_from_spec(spec)
        sys.modules[COLLEGE_PACKAGE] = package
        spec.loader.exec_module(package)
    return import_module(f"{COLLEGE_PACKAGE}.{name}")


def college_database():
    return os.environ.get("SPO_DATABASE_URL", f"sqlite:///{(COLLEGE / 'data/admissions.sqlite3').as_posix()}")


def create_app():
    secret = os.environ.get("JWT_SECRET", "").encode()
    if len(secret) < 32:
        raise RuntimeError("Задайте JWT_SECRET длиной не менее 32 байт")
    # Полученные в разных контурах токены не должны открывать чужую базу.
    local_registration = os.environ.get("LOCAL_DEMO_REGISTRATION") == "1"
    university = university_app(jwt_secret=digest(secret, b"bgtu-vuz", sha256).hex(),
                                local_registration=local_registration)
    college = college_module("api").create_app(
        database_url=college_database(),
        jwt_secret=digest(secret, b"bgtu-spo", sha256).hex(),
        local_registration=local_registration,
        frontend_dist=COLLEGE / "frontend" / "dist-unified",
    )

    @asynccontextmanager
    async def lifespan(_app):
        async with AsyncExitStack() as stack:
            await stack.enter_async_context(university.router.lifespan_context(university))
            await stack.enter_async_context(college.router.lifespan_context(college))
            yield

    async def select_level(_request):
        return FileResponse(ROOT / "frontend" / "public" / "admission-level.html")

    async def launch_status(_request):
        return PlainTextResponse("bgtu-unified")

    launch_id = os.environ.get("ADMISSIONS_LAUNCH_ID", "")

    async def launch_instance(_request):
        return PlainTextResponse(launch_id)

    return Starlette(routes=[
        Route("/launch-status", launch_status),
        Route("/launch-instance", launch_instance),
        Route("/", select_level),
        Mount("/spo", app=college),
        Mount("/", app=university),
    ], lifespan=lifespan)


def main():
    parser = argparse.ArgumentParser(description="Служебные команды объединённой АИС")
    parser.add_argument("command", choices=["seed-spo-demo", "invite-spo"])
    args = parser.parse_args()
    if args.command == "seed-spo-demo":
        college_module("practice_demo").seed(college_database())
    else:
        db = college_module("db").Database(college_database())
        try:
            db.create_schema()
            with db.uow() as session:
                code = college_module("security").issue_invitation(session, "operator")
            print(code)
        finally:
            db.engine.dispose()


if __name__ == "__main__":
    main()
