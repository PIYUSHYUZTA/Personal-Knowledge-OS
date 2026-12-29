# Contributing to Personal Knowledge OS

Thank you for your interest! You can help with a bug report, an idea or a pull request, and you don't need to know the whole project for any of them.

## Report a bug or suggest something

Open an [issue](https://github.com/PIYUSHYUZTA/Personal-Knowledge-OS./issues/new/choose). For a bug, say what you did, what you expected and what happened instead. Leave out private notes and your `.env` file, because everyone can read an issue.

Found a security problem? Please [report it privately](https://github.com/PIYUSHYUZTA/Personal-Knowledge-OS./security/advisories/new) instead.

## Set up the project

1. Fork the repository on GitHub and clone your fork. Then follow the [quick start](README.md#quick-start) from step 2 on.
2. Run the tests from the `backend` folder. All of them should pass, except for one that is marked as an expected failure (`xfailed`).

   Windows:

   ```powershell
   venv\Scripts\python -m pytest tests
   ```

   macOS or Linux:

   ```bash
   venv/bin/python -m pytest tests
   ```

The tests need no `.env` file, no internet connection and no search model.

## Make a change

1. Pick an issue and write a short comment that you're working on it. Issues marked [good first issue](https://github.com/PIYUSHYUZTA/Personal-Knowledge-OS./labels/good%20first%20issue) need little knowledge of the project. For an idea of your own, open an issue first, so that we can agree on it before you spend time.
2. Create a branch, for example `git switch -c keep-name-spelling`.
3. Keep to one topic. Two small pull requests are easier to check than a big one.
4. Add a test for what you changed, and run all tests again.
5. Push your branch and open a pull request. Say what is different now and how you checked it. GitHub then runs the tests and builds the web app by itself. For your first pull request, I have to start this check by hand, so it may take a while.

**If you change how files are read, cut or searched,** also run the search test before and after, and write both results into the pull request:

```bash
venv/bin/python evaluation/score_search.py
```

On Windows, start the command with `venv\Scripts\python` instead. The first run downloads the search model (about 90 MB). In the README you can see [what the numbers mean](README.md#how-well-the-search-works).

## Good to know

- [How it works](README.md#how-it-works) explains the way from a file to an answer and shows which folder holds what.
- You may use AI tools. I do too. Please run the code yourself and make sure you can explain it.
- I'm a student and work on this in my free time, so an answer can take a few days.
- Your contribution will be published under the project's [MIT license](LICENSE).
