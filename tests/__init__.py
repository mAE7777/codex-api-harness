import subprocess
import sys


def run_child(entrypoint, args, *, cwd, timeout, env=None, text=False):
    watchdog = (
        "import faulthandler, runpy, sys;"
        "faulthandler.enable();"
        "faulthandler.dump_traceback_later(int(sys.argv.pop(1)));"
        "kind = sys.argv.pop(1);"
        "sys.argv.pop(0);"
        "runpy.run_module(sys.argv[0], run_name='__main__', alter_sys=True)"
        " if kind == '-m' else runpy.run_path(sys.argv[0], run_name='__main__')"
    )
    try:
        return subprocess.run([sys.executable, '-B', '-c', watchdog, str(timeout - 5),
                               *entrypoint, *args], cwd=cwd, env=env,
                              capture_output=True, timeout=timeout, text=text)
    except subprocess.TimeoutExpired as error:
        stderr = (error.stderr or b'').decode(errors='replace')
        raise AssertionError(f'Child {entrypoint} timed out after {timeout}s:\n{stderr}') from error