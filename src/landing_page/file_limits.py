"""The per-file limit is also exposed to the editor and upload UI."""
MAX_FILE_MIB = 10
MAX_FILE_BYTES = MAX_FILE_MIB * 1024 * 1024
SIZE_ERROR = f'File exceeds {MAX_FILE_MIB} MiB.'


def check_size(size, error_class):
    if size > MAX_FILE_BYTES:
        raise error_class(SIZE_ERROR)
