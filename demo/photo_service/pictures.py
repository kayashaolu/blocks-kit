"""Block: photo-service
Type: Service
Owns: nothing
May call: photo-files, photo-vectors, shelf-db, print-shop
"""
# A stand-in for an upload: a picture made from the words, so that the demonstration needs no photos.
import hashlib
import struct
import zlib


def picture(words):
    """A 64 x 64 PNG of one colour, taken from the words."""
    colour = hashlib.sha256(words.encode()).digest()[:3]
    rows = (b"\0" + colour * 64) * 64

    def chunk(kind, data):
        return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))
    return b"\x89PNG\r\n\x1a\n" + chunk(b"IHDR", struct.pack(">IIBBBBB", 64, 64, 8, 2, 0, 0, 0)) \
        + chunk(b"IDAT", zlib.compress(rows)) + chunk(b"IEND", b"")
