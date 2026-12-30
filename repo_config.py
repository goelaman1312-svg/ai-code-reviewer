"""The optional settings file .reviewer.yml in the repository being reviewed.

Example:
    ignore:
      - "docs/*"
      - "*.md"
    extra_rules: |
      Also report any use of print() instead of logging.
    max_files: 5

No file means normal settings. A broken file must never stop a review: we use the normal
value for the broken part and say so in the review.
"""
from dataclasses import dataclass
from fnmatch import fnmatchcase

import yaml
from github import GithubException

from settings import MAX_FILES_PER_REVIEW

CONFIG_FILE = ".reviewer.yml"
MAX_FILES_LIMIT = MAX_FILES_PER_REVIEW  # a repository may ask for fewer, never more
MAX_RULES_CHARS = 2000


@dataclass
class RepoConfig:
    ignore: tuple = ()
    extra_rules: str = ""
    max_files: int = MAX_FILES_LIMIT

    def is_ignored(self, path: str) -> bool:
        name = path.rsplit("/", 1)[-1]
        for pattern in self.ignore:
            if pattern.endswith("/"):
                pattern += "*"  # "docs/" means everything inside docs
            # A pattern without "/" also matches the file name in any folder.
            if fnmatchcase(path, pattern) or ("/" not in pattern and fnmatchcase(name, pattern)):
                return True
        return False


def parse_config(text: str):
    """Returns (config, list of problems in plain words)."""
    config, problems = RepoConfig(), []
    try:
        data = yaml.safe_load(text)  # safe_load: the file can never run code
    except yaml.YAMLError:
        return config, ["it is not valid YAML, so all normal settings were used"]
    if data is None:
        return config, []
    if not isinstance(data, dict):
        return config, ["it should be a list of settings, so all normal settings were used"]

    unknown = [str(k) for k in data if k not in ("ignore", "extra_rules", "max_files")]
    if unknown:
        problems.append("unknown setting(s): " + ", ".join(unknown))

    ignore = data.get("ignore")
    if isinstance(ignore, list) and all(isinstance(p, str) for p in ignore):
        config.ignore = tuple(ignore)
    elif ignore is not None:
        problems.append("`ignore` must be a list of file patterns")

    rules = data.get("extra_rules")
    if isinstance(rules, str):
        config.extra_rules = rules.strip()[:MAX_RULES_CHARS]
    elif rules is not None:
        problems.append("`extra_rules` must be text")

    max_files = data.get("max_files")
    if type(max_files) is int and max_files >= 1:
        config.max_files = min(max_files, MAX_FILES_LIMIT)
    elif max_files is not None:
        problems.append("`max_files` must be a whole number, 1 or more")

    return config, problems


def load_config(repo, ref: str):
    """Read .reviewer.yml as it is at the commit `ref`. Returns (config, problems)."""
    try:
        content = repo.get_contents(CONFIG_FILE, ref=ref)
    except GithubException as e:
        if e.status == 404:
            return RepoConfig(), []  # no settings file, which is normal
        raise  # GitHub trouble: let the job queue retry, do not silently ignore the settings
    try:
        text = content.decoded_content.decode("utf-8-sig")
    except (AttributeError, AssertionError, UnicodeDecodeError):  # a folder, or not text
        return RepoConfig(), ["it could not be read, so all normal settings were used"]
    return parse_config(text)
