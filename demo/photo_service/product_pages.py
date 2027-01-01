"""Block: photo-service
Type: Service
Owns: nothing
May call: photo-files, photo-vectors, shelf-db, print-shop
"""
# The product's own page, and the kit's helper it listens with.
import os

from flask import Blueprint, send_from_directory

import kit

PAGE = os.path.join(os.path.dirname(os.path.dirname(os.path.abspath(__file__))), "shelf_page")
HELPERS = os.path.join(os.path.dirname(os.path.abspath(kit.__file__)), "outside", "page")


def pages():
    routes = Blueprint("product", __name__)

    @routes.get("/shelf/")
    def shelf():
        return send_from_directory(PAGE, "index.html")

    @routes.get("/shelf/page/<name>")
    def file(name):
        return send_from_directory(HELPERS if name == "listen.js" else PAGE, name)

    return routes
