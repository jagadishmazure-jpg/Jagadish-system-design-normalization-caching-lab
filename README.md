# System Design Lab: Normalization and Caching

By Aventure Cloud.

Store one fact in one home, copy only on purpose, and put a cache in front of the database without letting it lie. Fictional NorthHarvest Retail Group examples, standard library only.

## Run

```bash
uv run --with pytest pytest -q
uv run python demos/demo.py
```

No third-party runtime dependencies; Python 3.11+ standard library only.
Learners work from our Confluence and portfolio projects, with trainers
teaching from basic to experience level.

## Layout

- `src/normalization_caching_lab/core.py` - the whole lab in one readable module
- `tests/test_core.py` - behaviour, bypass and reject tests
- `demos/demo.py` - prints the numbers quoted in the study document
- `knowledge/notes.md` - short revision notes
