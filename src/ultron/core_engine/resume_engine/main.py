import os
import shutil
import subprocess
import tempfile
from pathlib import Path

from ultron.config import get_ultron_home


_COMPILERS = ("tectonic", "latexmk", "pdflatex", "xelatex", "lualatex")


def find_latex_compiler() -> str | None:
    """Find a supported LaTeX compiler, honoring the explicit override first."""
    override = os.getenv("ULTRON_LATEX_COMPILER")
    if override:
        candidate = Path(override).expanduser()
        if candidate.is_file() and os.access(candidate, os.X_OK):
            return str(candidate.resolve())
        return shutil.which(override)

    bundled = get_ultron_home() / "bin" / "tectonic"
    if bundled.is_file() and os.access(bundled, os.X_OK):
        return str(bundled.resolve())

    for compiler in _COMPILERS:
        executable = shutil.which(compiler)
        if executable:
            return executable
    return None


def _compile_command(exe: str | Path, tex: Path, outdir: Path) -> list[str]:
    executable = str(exe)
    name = Path(executable).name.lower()
    if name == "tectonic":
        return [executable, "--outdir", str(outdir), str(tex)]
    if name == "latexmk":
        return [
            executable,
            "-pdf",
            "-interaction=nonstopmode",
            "-halt-on-error",
            f"-outdir={outdir}",
            str(tex),
        ]
    if name in {"pdflatex", "xelatex", "lualatex"}:
        return [
            executable,
            "-interaction=nonstopmode",
            "-halt-on-error",
            f"-output-directory={outdir}",
            str(tex),
        ]
    raise ValueError(f"Unsupported LaTeX compiler: {executable}")


def _tail_log(stdout: str | bytes | None, stderr: str | bytes | None, limit: int = 40) -> str:
    parts = []
    for part in (stdout, stderr):
        if isinstance(part, bytes):
            part = part.decode("utf-8", errors="replace")
        if part:
            parts.append(part)
    lines = "\n".join(parts).splitlines()
    return "\n".join(lines[-limit:])


def build_resume(
    latex_source: str,
    output_name: str,
    output_dir: Path | str | None = None,
    compiler: Path | str | None = None,
    timeout: int = 180,
) -> dict:
    directory = (
        Path(output_dir).expanduser()
        if output_dir is not None
        else get_ultron_home() / "data" / "resumes" / "tailored"
    )
    requested_name = Path(output_name).name
    if not requested_name or requested_name in {".", ".."}:
        raise ValueError("output_name must be a file name")
    tex_name = Path(requested_name)
    if tex_name.suffix.lower() != ".tex":
        tex_name = tex_name.with_suffix(".tex")

    tex_path = directory / tex_name
    pdf_path = tex_path.with_suffix(".pdf")
    try:
        directory.mkdir(parents=True, exist_ok=True)
        pdf_path.unlink(missing_ok=True)
        tex_path.write_text(latex_source, encoding="utf-8")
    except OSError as error:
        return {
            "status": "compile_failed",
            "message": f"Could not prepare resume files: {error}",
            "tex_path": str(tex_path.resolve()),
            "pdf_path": None,
            "compiler": str(compiler) if compiler is not None else None,
            "log": str(error),
        }

    selected_compiler = str(compiler) if compiler is not None else find_latex_compiler()
    if selected_compiler is None:
        return {
            "status": "compiler_missing",
            "message": "LaTeX source was saved, but no supported compiler was found.",
            "tex_path": str(tex_path.resolve()),
            "pdf_path": None,
            "compiler": None,
            "log": "",
        }

    try:
        with tempfile.TemporaryDirectory(prefix="ultron-latex-") as temporary_dir:
            output_directory = Path(temporary_dir)
            command = _compile_command(selected_compiler, tex_path.resolve(), output_directory)
            try:
                result = subprocess.run(
                    command,
                    cwd=directory,
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                    check=False,
                )
            except subprocess.TimeoutExpired as error:
                log = _tail_log(error.stdout, error.stderr)
                return {
                    "status": "compile_failed",
                    "message": f"LaTeX compilation timed out after {timeout} seconds.",
                    "tex_path": str(tex_path.resolve()),
                    "pdf_path": None,
                    "compiler": selected_compiler,
                    "log": log,
                }

            log = _tail_log(result.stdout, result.stderr)
            compiled_pdf = output_directory / pdf_path.name
            if result.returncode != 0:
                return {
                    "status": "compile_failed",
                    "message": f"LaTeX compiler exited with status {result.returncode}.",
                    "tex_path": str(tex_path.resolve()),
                    "pdf_path": None,
                    "compiler": selected_compiler,
                    "log": log,
                }
            if not compiled_pdf.is_file():
                return {
                    "status": "compile_failed",
                    "message": "LaTeX compiler succeeded but did not produce the expected PDF.",
                    "tex_path": str(tex_path.resolve()),
                    "pdf_path": None,
                    "compiler": selected_compiler,
                    "log": log,
                }
            shutil.copy2(compiled_pdf, pdf_path)
    except (OSError, ValueError) as error:
        try:
            pdf_path.unlink(missing_ok=True)
        except OSError:
            pass
        return {
            "status": "compile_failed",
            "message": f"LaTeX compilation failed: {error}",
            "tex_path": str(tex_path.resolve()),
            "pdf_path": None,
            "compiler": selected_compiler,
            "log": str(error),
        }

    return {
        "status": "compiled",
        "message": "LaTeX source was compiled successfully.",
        "tex_path": str(tex_path.resolve()),
        "pdf_path": str(pdf_path.resolve()),
        "compiler": selected_compiler,
        "log": log,
    }