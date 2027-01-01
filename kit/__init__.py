"""A reusable observability kit. Read kit/README.md for the contract.

Import the parts you need by module, so a program only needs the libraries of the parts it uses:
    from kit.record import Recorder                 (psycopg)
    from kit.blocks.database import Database        (psycopg)
    from kit.blocks.queue import Queue              (redis)
    from kit.blocks.key_value import KeyValue       (redis)
    from kit.blocks.file_store import FileStore     (nothing more)
    from kit.blocks.vector_database import VectorDatabase  (psycopg)
    from kit.blocks.worker import Worker            (nothing more)
    from kit.blocks.service import Service          (flask)
    from kit.outside.clock import Clock             (psycopg)
    from kit.outside.calls import call_out          (nothing more)
    from kit.outside.live import Live               (flask; redis client)
    from kit.outside.listeners import Listeners     (nothing more)
    from kit.record.runs import Runs, allow         (psycopg)
    from kit.console.actions import SupportActions  (flask, psycopg)
    from kit.console.api import mount               (flask, psycopg, redis)
    from kit.programs.loops import every            (psycopg)
The File Store's own program is kit.programs.file_server:app (flask).
"""
from kit.outside import home as home          # for "from kit import home"
