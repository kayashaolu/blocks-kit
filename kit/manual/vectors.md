# Part: Vector Database

Read this if `design.json` has a block of type `Vector Database`. Reasons: `kit/WHY.md`, "Vector Database".

## Vector Database

### `VectorDatabase(recorder, block_name, VECTOR_DATABASE_URL, dimensions, most)`

Finds what is most alike. A Postgres with the `vector` extension, **a database of its own**, not the record's.

```python
from kit.blocks.vector_database import VectorDatabase
photos = VectorDatabase(recorder, "photo-vectors", VECTOR_DATABASE_URL, dimensions=384, most=10)
photos.put(run_id, "cat", vector, about="a cat on a chair")           # about: words or a small dict, given back by search
photos.search(run_id, vector, 5, asked="something furry")             # [{"item_id", "about", "distance"}], nearest first
photos.delete(run_id, "cat")                                          # True if there was one
photos.count(run_id); photos.ids(run_id)                              # not recorded
```

- **The kit never makes a vector. The design does**, with a model it runs itself. Use the same model for what is stored and for what is searched.
- Distance is cosine distance: 0 the same direction, 1 unrelated, 2 opposite. A vector of only zeros is refused.
- `dimensions` is at most 2000 and cannot change once the table exists. One database holds one Vector Database block.
- The table `kit_vectors` and its index are made before the first use, safely when two programs start together. `"owns": {"tables": ["kit_vectors"]}`.
- A search of the live system is very fast and *nearly* exact. One in a simulation is exact, item by item: right for the few thousand it holds.
- `asked` and `about` are in the record, and hidden from those who watch without the owner's key.
- Whoever stores or searches has the block in its `talks_to`.
- Actions: **`stored`**, **`deleted`** (subject: the item id), **`searched`** (subject: what was asked). Each can be a step of a path. Detail: about; found, nearest, distance, ms.
