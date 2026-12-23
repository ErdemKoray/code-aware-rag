"""The names of the built-in namespace, as fixed data (decision D15).

`dir(builtins)` depends on the interpreter and the system that run the tool:
`PythonFinalizationError` exists from 3.13, `WindowsError` only on Windows. The chunks and the
graph would then differ for the same repository. This is the union over the supported versions
(3.12 to 3.14) and systems; the names the site module adds (`exit`, `quit`, `help`, ...) are
included, since code calls them.

`tests/test_builtin_names.py` checks the running interpreter against it.
"""

# The names of `dir(builtins)` on Python 3.14.7 (Windows), without the interactive `_`.
BUILTIN_NAMES: frozenset[str] = frozenset(
    (
        "ArithmeticError AssertionError AttributeError BaseException BaseExceptionGroup "
        "BlockingIOError BrokenPipeError BufferError BytesWarning ChildProcessError "
        "ConnectionAbortedError ConnectionError ConnectionRefusedError ConnectionResetError "
        "DeprecationWarning EOFError Ellipsis EncodingWarning EnvironmentError Exception "
        "ExceptionGroup False FileExistsError FileNotFoundError FloatingPointError FutureWarning "
        "GeneratorExit IOError ImportError ImportWarning IndentationError IndexError "
        "InterruptedError IsADirectoryError KeyError KeyboardInterrupt LookupError MemoryError "
        "ModuleNotFoundError NameError None NotADirectoryError NotImplemented "
        "NotImplementedError OSError OverflowError PendingDeprecationWarning PermissionError "
        "ProcessLookupError PythonFinalizationError RecursionError ReferenceError "
        "ResourceWarning RuntimeError RuntimeWarning StopAsyncIteration StopIteration "
        "SyntaxError SyntaxWarning SystemError SystemExit TabError TimeoutError True TypeError "
        "UnboundLocalError UnicodeDecodeError UnicodeEncodeError UnicodeError "
        "UnicodeTranslateError UnicodeWarning UserWarning ValueError Warning WindowsError "
        "ZeroDivisionError _IncompleteInputError __build_class__ __debug__ __doc__ __import__ "
        "__loader__ __name__ __package__ __spec__ abs aiter all anext any ascii bin bool "
        "breakpoint bytearray bytes callable chr classmethod compile complex copyright credits "
        "delattr dict dir divmod enumerate eval exec exit filter float format frozenset getattr "
        "globals hasattr hash help hex id input int isinstance issubclass iter len license list "
        "locals map max memoryview min next object oct open ord pow print property quit range "
        "repr reversed round set setattr slice sorted staticmethod str sum super tuple type vars "
        "zip"
    ).split()
)
