"""Manual user-selected UTF-8 note files only; never callable by model actions."""
from pathlib import Path
from .session import Rejected, MAX_NOTE

MAX_NOTE_BYTES=MAX_NOTE * 4 + 3

def validate_note(text):
    if not isinstance(text,str):
        raise Rejected("Note must contain plain UTF-8 text.")
    text=text.replace("\r\n","\n").replace("\r","\n")
    if len(text)>MAX_NOTE or any(not c.isprintable() and c!="\n" for c in text):
        raise Rejected("Use at most 8,000 plain-text characters. Control characters are not accepted.")
    return text

def load_note(path):
    path=Path(path)
    if path.suffix.lower()!=".txt" or not path.is_file():
        raise Rejected("Choose an existing .txt file.")
    try:
        with path.open("rb") as f:
            data=f.read(MAX_NOTE_BYTES+1)
        if len(data)>MAX_NOTE_BYTES:
            raise Rejected("Text file exceeds workspace size limit.")
        return validate_note(data.decode("utf-8-sig"))
    except (OSError,UnicodeError):
        raise Rejected("Cannot read the selected file as UTF-8 text.") from None

def save_note(path,text):
    path=Path(path)
    if path.suffix.lower()!=".txt":
        raise Rejected("Choose a new .txt file.")
    text=validate_note(text)
    try:
        # Exclusive creation: never silently overwrite a user's existing document.
        with path.open("x",encoding="utf-8",newline="\n") as f:
            f.write(text)
    except FileExistsError:
        raise Rejected("That file already exists. Choose a new filename; no overwrite was performed.") from None
    except OSError:
        raise Rejected("Unable to save the selected text file completely.") from None
