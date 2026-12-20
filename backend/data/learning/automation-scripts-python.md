title: Writing automation scripts in Python
topics: automation, scripting, python, scripts, cli, logging, error handling
level: beginner

## Start with the task, not the code
Write down the manual steps you repeat, the inputs they need and what "done" looks like. A good first automation is small, frequent and boring: renaming files, calling one API, or checking a report. Automate one step, run it next to the manual process, then add the next step.

## A script skeleton
Put the work in functions and call them from a `main()` function guarded by `if __name__ == "__main__":`. This lets you import and test the functions. Read inputs with the standard `argparse` module so the script has `--help` and clear flags, for example `--input`, `--dry-run` and `--verbose`.

## Logging instead of print
Use the standard `logging` module. Set the level once (`logging.basicConfig(level=logging.INFO)`) and log what the script is doing, which item failed and why. Logs make a scheduled script debuggable when nobody is watching it.

## Handling errors
Catch the specific exceptions you expect, such as a missing file or a failed HTTP call, and log them with context. Let unexpected errors stop the script with a non-zero exit code (`sys.exit(1)`), so a scheduler or pipeline can see it failed. Retry network calls a few times with a growing wait between attempts.

## Make it safe to run twice
A script is idempotent when running it again does no extra harm: it skips items it already processed, or it checks the current state before changing it. Add a `--dry-run` flag that prints what would change without changing anything.

## Secrets and configuration
Never put passwords, tokens or API keys in the script. Read them from environment variables (`os.environ["NAME"]`) or a secrets manager, and keep settings such as URLs in a config file or flags.

## Testing a script
Test the functions with `pytest` using small sample inputs, including an empty input and a bad input. Run the whole script once on a copy of real data before running it on the real thing.
