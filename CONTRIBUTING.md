# Contributing to LANtern

Thanks for helping out. Small fixes, new ideas and bug reports are all welcome, and
it is fine if this is your first pull request.

## Reporting a bug

Open an issue with what you did, what you expected and what happened. Include your
operating system and Python version. Remove private device names and addresses first.

## Your first pull request

1. Pick an [open issue](https://github.com/ItzYaBoiQuickzy/LANtern/issues) and leave a
   comment that you are working on it. For a bigger idea of your own, open an issue
   first so we can agree on the approach.
2. Press **Fork** at the top of the GitHub page to get your own copy, then download
   it, with your username in place of `YOU`:

   ```
   git clone https://github.com/YOU/LANtern.git
   cd LANtern
   ```

3. Create a branch, which keeps your change separate:

   ```
   git switch -c my-change
   ```

4. Make your change, and look at it in the demo. This never touches your network:

   ```
   python app.py --demo
   ```

5. Run the tests. Add or update one when behaviour changes:

   ```
   python -m unittest discover -s tests
   ```

6. Commit and push:

   ```
   git add the-files-you-changed
   git commit -m "Say what it does in a few words"
   git push -u origin my-change
   ```

7. Open your fork on GitHub and press **Compare & pull request**. Explain what changed
   and why.

If `python` is not found, use `py` on Windows or `python3` on Linux.

## Where things are

| File | What it does |
|---|---|
| `app.py` | Settings, checks, the web server and its API |
| `scanner.py` | Finds devices: pings, MAC addresses and names |
| `store.py` | Remembers found devices in SQLite |
| `static/` | The page: plain HTML, CSS and JavaScript |
| `tests/` | The tests, which use made-up networks |

## Guidelines

- Use only the Python standard library, and plain HTML, CSS and JavaScript.
- Support Python 3.10 and newer on Windows and Linux, without admin rights.
- Keep the default address at `127.0.0.1`.
- Tests must never scan a real network.
- Treat device names as untrusted, and show them as plain text.
- Never commit a real `config.json` or `lantern.db`.
