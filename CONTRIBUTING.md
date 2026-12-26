# Contributing

Issues and pull requests are welcome. Please keep the core dependency-free,
add a labeled benchmark case for every new violation code, and run the test
suite before opening a pull request:

```bash
PYTHONPATH=src python3 -m unittest discover -s tests
```
