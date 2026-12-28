# Python notes

Create one virtual environment per project, so that the package versions of two projects never clash.

Never use a list as the default value of a parameter. It is created once, when the function is defined, and all calls share it. Use `None` and create the list inside.

A generator with `yield` produces one item at a time. That way even a log file of many gigabytes can be processed with little memory.

`==` compares values, `is` checks whether two names refer to the same object. Use `is` only for `None`.

Threads do not speed up calculations in the standard version of Python, because the global interpreter lock lets only one of them run at a time. They are fine for downloads. For heavy calculations, start several processes.

`with open(...)` closes the file even if an error occurs halfway.
