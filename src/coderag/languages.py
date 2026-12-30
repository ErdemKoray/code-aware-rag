"""Which language a file is written in, by its name (S26).

Used to report what a repository holds. What reads a file is decided by the readers themselves
(`coderag.adapters.registry`); this only gives the rest a name, `text` when nothing is known.
"""

from pathlib import PurePosixPath

_SUFFIXES = {
    "python": "py pyi pyw",
    "markdown": "md markdown mdx",
    "typescript": "ts tsx mts cts",
    "javascript": "js jsx mjs cjs",
    "csharp": "cs csx",
    "java": "java",
    "go": "go",
    "rust": "rs",
    "php": "php phtml",
    "ruby": "rb rake gemspec ru",
    "kotlin": "kt kts",
    "swift": "swift",
    "scala": "scala sc sbt",
    "groovy": "groovy gradle",
    "dart": "dart",
    "elixir": "ex exs heex",
    "erlang": "erl hrl",
    "haskell": "hs",
    "clojure": "clj cljs cljc edn",
    "fsharp": "fs fsx fsi",
    "vb": "vb",
    "lua": "lua",
    "perl": "pl pm",
    "r": "r rmd",
    "julia": "jl",
    "c": "c h",
    "cpp": "cc cpp cxx hh hpp hxx",
    "objective-c": "m mm",
    "zig": "zig",
    "solidity": "sol",
    "shell": "sh bash zsh fish ksh",
    "powershell": "ps1 psm1 psd1",
    "batch": "bat cmd",
    "vue": "vue",
    "svelte": "svelte",
    "astro": "astro",
    "html": "html htm xhtml",
    "template": "j2 jinja jinja2 erb ejs hbs mustache liquid cshtml razor twig tmpl tpl template",
    "css": "css scss sass less",
    "sql": "sql ddl",
    "yaml": "yaml yml",
    "json": "json jsonc json5 webmanifest",
    "toml": "toml",
    "ini": "ini cfg conf properties editorconfig env",
    "xml": "xml xsd xsl xslt csproj fsproj vbproj props targets config resx slnx nuspec plist",
    "protobuf": "proto",
    "graphql": "graphql gql graphqls",
    "terraform": "tf tfvars hcl",
    "prisma": "prisma",
    "dockerfile": "dockerfile",
    "restructuredtext": "rst",
}
_BY_SUFFIX = {f".{suffix}": name for name, all_ in _SUFFIXES.items() for suffix in all_.split()}
_BY_NAME = {
    "makefile": "make",
    "gnumakefile": "make",
    "cmakelists.txt": "cmake",
    "jenkinsfile": "groovy",
    "gemfile": "ruby",
    "rakefile": "ruby",
    "gradlew": "shell",
    "go.mod": "go-mod",
    "go.work": "go-mod",
}
TEXT = "text"


def is_dockerfile(path: str) -> bool:
    """`Dockerfile`, `Dockerfile.dev`, `api.Dockerfile`, `Containerfile`."""
    name = PurePosixPath(path).name.lower()
    return name.split(".")[0] in ("dockerfile", "containerfile") or name.endswith(".dockerfile")


def language_of(path: str) -> str:
    name = PurePosixPath(path).name.lower()
    if is_dockerfile(path):
        return "dockerfile"
    return _BY_NAME.get(name) or _BY_SUFFIX.get(PurePosixPath(name).suffix, TEXT)
