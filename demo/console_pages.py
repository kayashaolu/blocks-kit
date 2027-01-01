"""Only for the demonstration: the Service also hands out the built console, so that one address is enough.
A design publishes the console as a static site instead. This is no block of the design."""
from flask import Blueprint, redirect, send_from_directory


def pages(folder):
    routes = Blueprint("console", __name__)

    @routes.get("/admin/")
    @routes.get("/admin/<path:name>")
    def admin(name="index.html"):
        return send_from_directory(folder, name)

    @routes.get("/")
    def home():
        return redirect("/admin/")

    return routes
