import inspect
import shlex
import json
import ctypes
import hashlib
import shutil
import os
import sys
from pathlib import Path
from colorama import Fore, init
init(autoreset=True)


class Repository:
    STORAGE_NAME = ".lamevcs"

    def __init__(self, root_path):
        self.root = Path(root_path)
        self.storage_dir = self.root / self.STORAGE_NAME
        self.objects_dir = self.storage_dir / "objects"
        self.commits_dir = self.storage_dir / "commits"
        self.current_state = self.storage_dir / "current_state.json"
        self.head_file = self.storage_dir / "HEAD"
        self.ignore_list = [self.STORAGE_NAME]

    def _hide_on_windows(self):
        try:
            ctypes.windll.kernel32.SetFileAttributesW(str(self.storage_dir), 0x02)
        except AttributeError:
            pass

    def _get_hash(self, file_path, chunk_size = 65536):
        hasher = hashlib.sha256()
        with open(file_path, "rb") as f:
            while chunk := f.read(chunk_size):
                hasher.update(chunk)
        return hasher.hexdigest()

    def _scan_current_state(self, save_to_objects = False):
        if save_to_objects:
            self.objects_dir.mkdir(parents=True, exist_ok=True)

        state = {}
        files = {}
        empty_dirs = []

        for current_root, dirs, filenames in os.walk(self.root):
            dirs[:] = [d for d in dirs if d not in self.ignore_list]

            current_path = Path(current_root)
            rel_dir = current_path.relative_to(self.root)

            if not dirs and not filenames and rel_dir != Path("."):
                empty_dirs.append(rel_dir.as_posix() + "/")
                continue

            for filename in filenames:
                item = Path(current_root) / filename
                file_hash = self._get_hash(item)
                rel_path = item.relative_to(self.root).as_posix()
                files[rel_path] = file_hash

                if save_to_objects:
                    target = self.objects_dir / file_hash
                    if not target.exists():
                        shutil.copy2(item, target)

        state["files"] = files
        state["empty_dirs"] = empty_dirs
        return state
    
    def _save_json(self, file_path, data):
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4, ensure_ascii=False)

    def _load_json(self, file_path):
        if not file_path.exists():
            return {}
        with open(file_path, "r", encoding="utf-8") as f:
            return json.load(f)

    def is_exist(self):
        return self.storage_dir.is_dir()

    def get_branches_names(self):
        return [branch.name for branch in self.commits_dir.iterdir()]

    def current_branch(self):
        if not self.is_exist():
            return None
        if not self.head_file.is_file():
            self.head_file.write_text("main")
        return self.head_file.read_text(encoding="utf-8").strip()

    def create_branch(self, name):
        new_branch_dir = self.commits_dir / name
        new_branch_dir.mkdir()

    def delete_branch(self, name):
        branch_dir = self.commits_dir / name
        if branch_dir in self.commits_dir.iterdir() and not name == "main" and not name == self.current_branch():
            shutil.rmtree(branch_dir)
            return True
        return False

    def switch_branch(self, name):
        rel = Path(name)
        dir = (self.commits_dir / rel).resolve()

        if dir.is_dir() and dir.name in self.get_branches_names():
            self.head_file.write_text(name)
            return True
        return False

    
    def init_storage(self):
        if not self.is_exist():
            self.storage_dir.mkdir()
            self.commits_dir.mkdir()
            self.create_branch("main")

            data = self._scan_current_state(save_to_objects=True)
            self._save_json(self.current_state, data)

            self._hide_on_windows()

    def get_status(self):
        old_state = self._load_json(self.current_state)
        new_state = self._scan_current_state()

        old_files_state = old_state.get("files", {})
        new_files_state = new_state.get("files", {})

        old_files = set(old_files_state.keys())
        new_files = set(new_files_state.keys())
        old_dirs = set(old_state.get("empty_dirs", []))
        new_dirs = set(new_state.get("empty_dirs", []))

        added = sorted(new_files - old_files) + sorted(new_dirs - old_dirs)
        deleted = sorted(old_files - new_files) + sorted(old_dirs - new_dirs)
        
        common_files = old_files & new_files
        modified = sorted(
            file for file in common_files 
            if old_files_state[file] != new_files_state[file]
        )

        return {
            "added": added,
            "deleted": deleted,
            "modified": modified
        }

    def commit(self, text):
        state = self._scan_current_state(save_to_objects=True)

        commit_name = f"{sum(1 for _ in self.commits_dir.iterdir()) + 1:03}-{text}"
        commit_json = self.commits_dir / commit_name

        self.commits_dir.mkdir(parents=True, exist_ok=True)

        self._save_json(commit_json, state)
        self._save_json(self.current_state, state)          



class CmdError(Exception):
    prefix = "[ERR]"
    color = Fore.RED

    def __init__(self, message):
        super().__init__(message)
        self.formatted = f"{self.color}{self.prefix} {message}"

class CmdSyntaxError(CmdError):
    prefix = "[SYN]"
    color = Fore.MAGENTA
class CmdWarning(CmdError):
    prefix = "[WARN]"
    color = Fore.YELLOW

class Cmd:
    def __init__(self):
        self.current_dir =  Path.cwd()

        self.COMMANDS = {
            "exit": self._exit,

            "cd": self._cd,
            "init": self._init,
            "deinit": self._deinit,
            "status": self._status,
            "branches": self._branches,
            "mkbranch": self._mkbranch,
            "rmbranch": self._rmbranch,
            "switch": self._switch
        }

    def _out(self, message, prefix = "[INFO]", color = "c"):
        COLORS = {
            "r": Fore.RED,
            "y": Fore.YELLOW,
            "g": Fore.GREEN,
            "c": Fore.CYAN
        }
        print(COLORS[color] + f"{prefix} {message}")

    def _get_repo(self):
        repo = Repository(self.current_dir)
        if not repo.is_exist():
            raise CmdWarning("Storage was not initialized")
        return repo

    def _accept_arguments(self, args, expected):
        command = inspect.currentframe().f_back.f_code.co_name
        if command[0] == "_":
            command = command[1:]
        accepted = len(args)
        if (not accepted == expected):
            raise CmdSyntaxError(f"'{command}' expected {expected} arguments got {accepted}")
      
        return args

    def _exit(self, args):
        self._accept_arguments(args, 0)
        os.system("cls")
        sys.exit(0)

    def _cd(self, args):
        (raw_path,) = self._accept_arguments(args, 1)

        if raw_path == "..":
            self.current_dir = self.current_dir.parent
            return
        
        rel = Path(raw_path)
        dir = (self.current_dir / rel).resolve()

        if dir.is_dir():
            self.current_dir = dir
            return

        raise CmdSyntaxError("Such directory does not exist")

    def _init(self, args):
        self._accept_arguments(args, 0)

        repo = Repository(self.current_dir)
        if repo.is_exist():
            raise CmdWarning("Storage is already initialized")
        
        repo.init_storage()
        return self._out("Storage initialized", prefix="[OK]", color="g")

    def _deinit(self, args):
        self._accept_arguments(args, 0)
        repo = self._get_repo()
        shutil.rmtree(repo.storage_dir)
        return self._out("Storage deinitialized", prefix="[DEL]", color="r")
    
    def _status(self, args):
        self._accept_arguments(args, 0)
        repo = self._get_repo()
        status = repo.get_status()

        if sum(len(v) for v in status.values()) == 0:
            return self._out("Nothing changed")
        
        for v in status["added"]:
            self._out(v, prefix="[ADD]", color="g")

        for v in status["modified"]:
            self._out(v, prefix="[MOD]", color="y")

        for v in status["deleted"]:
            self._out(v, prefix="[DEL]", color="r")

    def _branches(self, args):
        self._accept_arguments(args, 0)
        repo = self._get_repo()
        branches_names = repo.get_branches_names()
        for i in range(len(branches_names)):
            name = branches_names[i]
            if not name == repo.current_branch():
                continue
            branches_names[i] = "* " + name

        self._out("\n".join(branches_names), "")

    def _mkbranch(self, args):
        invalid_chars = set('\\/:*?"<>| ')
        (name,) = self._accept_arguments(args, 1)
        repo = self._get_repo()
        branches_names = repo.get_branches_names()
        if name in branches_names:
            raise CmdWarning("Branch with this name already exists")
        if any(ch in invalid_chars for ch in name):
            raise CmdSyntaxError("Invalid branch name")
        repo.create_branch(name)
        self._out(f"Created new branch '{name}'", "[ADD]", "g")

    def _rmbranch(self, args):
        (name,) = self._accept_arguments(args, 1)
        if name == "main":
            raise CmdError("The 'main' branch cannot be deleted")
        repo = self._get_repo()
        if name == repo.current_branch():
            raise CmdWarning("An active branch cannot be deleted")
        if not repo.delete_branch(name):
            raise CmdWarning("Branch with this name does not exist")
        self._out(f"Branch '{name}' deleted", "[DEL]", "r")

    def _switch(self, args):
        (name,) = self._accept_arguments(args, 1) 
        repo = self._get_repo()
        if name == repo.current_branch():
            raise CmdWarning(f"'{name}' is already an active branch")
        if not repo.switch_branch(name):
            raise CmdWarning("Branch with this name does not exist")
        self._out(f"Switched to branch '{name}'")


    def is_repo(self):
        repo = Repository(self.current_dir)
        return repo.is_exist()

    def input(self, input, args):
        if input in self.COMMANDS:
            command = self.COMMANDS[input]
            return command(args)
      
        raise CmdSyntaxError(f"Command '{input}' does not exist")

    def head(self):
        if self.is_repo():
            repo = self._get_repo()
            return repo.current_branch()


def main():
    HEAD_COLOR = Fore.LIGHTBLUE_EX
    CD_COLOR =Fore.BLACK
    cmd = Cmd()

    while True:
        current_branch = cmd.head()
        if current_branch:
            raw_input = input(f"{HEAD_COLOR}({current_branch}){CD_COLOR} {cmd.current_dir}> {Fore.RESET}").strip()
        else:
            raw_input = input(f"{CD_COLOR}{cmd.current_dir}> {Fore.RESET}").strip()

        if not raw_input:
            continue

        parts =  [p.strip("\"'") for p in shlex.split(raw_input, posix=False)]
        command = parts[0].lower()
        args = parts[1:]

        try:  
            cmd.input(command, args)

        except CmdSyntaxError as e:
            print(e.formatted) 
        except CmdError as e:
            print(e.formatted) 
        except CmdWarning as e:
            print(e.formatted) 

        print()

            


if __name__ == "__main__":
    main()