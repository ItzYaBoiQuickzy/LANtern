# Contributing to LANtern

Thanks for helping out.

## Reporting a bug

Open an issue with what you did, what you expected and what happened. Include
your operating system and Python version. Remove any private device names or
addresses first.

## Making a change

1. For anything larger than a small fix, open an issue first so we can agree on
   the approach.
2. Fork the repository and create a branch.
3. Make your change, and add or update tests when behaviour changes.
4. Run the tests:

   ```
   python -m unittest discover -s tests -v
   ```

   If `python` is not found, use `py` on Windows or `python3` on Linux.
5. Open a pull request explaining what changed and why.

## Guidelines

- Use only the Python standard library, and plain HTML, CSS and JavaScript.
- Support Python 3.10 and newer on Windows and Linux.
- Keep the default address at `127.0.0.1`.
- Never commit a real `config.json`.
