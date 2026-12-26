import threading
import queue
import shlex
import json
import ctypes
import hashlib
import shutil
import time
import os
from datetime import datetime
from pathlib import Path
from colorama import Fore, init
init(autoreset=True)


class Repository:
    STORAGE_NAME = ".lamevcs"

    def __init__(self, root_path):
        self.root = Path(root_path)
        self.storage_dir = self.root / self.STORAGE_NAME
        self.objects_dir = self.storage_dir / 'objects'
        self.commits_dir = self.storage_dir / 'commits'
        self.current_state = self.storage_dir / 'current_state.json'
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

        for current_root, dirs, files in os.walk(self.root):
            dirs[:] = [d for d in dirs if d not in self.ignore_list]

            for filename in files:
                item = Path(current_root) / filename
                file_hash = self._get_hash(item)
                rel_path = item.relative_to(self.root).as_posix()
                state[rel_path] = file_hash

                if save_to_objects:
                    target = self.objects_dir / file_hash
                    if not target.exists():
                        shutil.copy2(item, target)

        return state
    
    def _save_json(self, file_path, data):
        with open(file_path, "w", encoding="utf-8") as f:
            json.dump(data, f, indent=4, ensure_ascii=False)

    def _load_json(self, file_path):
        if not file_path.exists():
            return {}
        with open(file_path, "r", encoding="utf-8") as f:
            return json.load(f)

    def init_storage(self):
        if not self.is_exist():
            self.storage_dir.mkdir()
            self.commits_dir.mkdir()

            data = self._scan_current_state(save_to_objects=True)
            self._save_json(self.current_state, data)

            self._hide_on_windows()

    def is_exist(self):
        return self.storage_dir.is_dir()     

    def has_old_versions(self):   
        if self.is_exist():
            if self.commits_dir.is_dir():
                return any(self.commits_dir.iterdir())
        
        return False

    def get_status(self):
        old_state = self._load_json(self.current_state)
        new_state = self._scan_current_state()

        old_files = set(old_state.keys())
        new_files = set(new_state.keys())

        added = sorted(new_files - old_files)
        deleted = sorted(old_files - new_files)
        
        common_files = old_files & new_files
        modified = sorted(
            file for file in common_files 
            if old_state[file] != new_state[file]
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


class DirectoryManager:
    def __init__(self, config_path: str = "directories.txt"):
        self.config_file = Path(config_path)
        self.directories = self._load()

    def _load(self):
        if not self.config_file.exists():
            self.config_file.write_text("", encoding="utf-8")
            return []
        
        lines = self.config_file.read_text(encoding="utf-8").splitlines()
        return [Path(line) for line in lines if line.strip()]

    def _save(self):
        text = "\n".join(str(p) for p in self.directories)
        self.config_file.write_text(text, encoding="utf-8")

    def get_dir(self, id):
        if not isinstance(id, int):
            if not id.isdigit():
                return None, Fore.RED + "ОЖИДАЛСЯ НОМЕР"
        
        id = int(id) - 1
        if id < 0 or id > len(self.directories) - 1:
            return None, Fore.RED + "НЕ СУЩЕСТВУЕТ ПОД ЭТИМ НОМЕРОМ"
        dir = self.directories[id]
        return dir, None

    def init(self, raw_path):
        clean_path = raw_path.strip().strip('"\'')
        path = Path(clean_path).resolve()
        
        if not path.is_dir():
            return Fore.RED + "НЕ СУЩЕСТВУЕТ ИЛИ НЕ ЯВЛЯЕТСЯ ПАПКОЙ"
        
        if path in self.directories:
            return Fore.GREEN + "ПАПКА УЖЕ ОТСЛЕЖИВАЕТСЯ"

        repo = Repository(path)
        found_repo = repo.is_exist()
        found_versions = repo.has_old_versions()
        repo.init_storage()

        self.directories.append(path)
        self._save()

        if found_versions:
            return Fore.GREEN + "ДОБАВЛЕНО , ОБНАРУЖЕНЫ СТАРЫЕ ВЕРСИИ"
        elif found_repo:
            return Fore.GREEN + "ДОБАВЛЕНО , ОБНАРУЖЕН ПУСТОЙ РЕПОЗИТОРИЙ"

        return Fore.GREEN + "ДОБАВЛЕНО"
    
    def deinit(self, dir):
        if dir not in self.directories:
            return Fore.RED + "ПАПКА НЕ ОТСЛЕЖИВАЕТСЯ"

        repo = Repository(dir)
        if repo.is_exist():
            shutil.rmtree(repo.storage_dir)
        self.directories.remove(dir)
        self._save()
        return Fore.RED + f"УДАЛЕНО : {str(dir)}"
             

def read_commands(cmd_queue):
    while True:
        cmd = input().strip()
        if cmd:
            cmd_queue.put(cmd)


def main():
    manager = DirectoryManager()
    command_queue = queue.Queue()

    reader_thread = threading.Thread(
        target=read_commands, 
        args=(command_queue,), 
        daemon=True
    )
    reader_thread.start()

    def get_dirs(id):
        if id == "all":
            return manager.directories, None
        else:
            dir, error = manager.get_dir(id)
            return [dir], error

    while True:
        while not command_queue.empty():
            cmd = command_queue.get()
            parts = shlex.split(cmd)
            parts[0] = parts[0].lower()

            match parts:
                case ["exit"]:
                    return   

                case ["init", directory]:
                    result = manager.init(directory)
                    print(result)

                case ["deinit", id]:
                    dirs, error = get_dirs(id)
                    if error:
                        print(error)
                    else:
                        for dir in dirs:
                            result = manager.deinit(dir)
                            print(result)

                case ["list"]:
                    dirs = manager.directories
                    if len(dirs) > 0:
                        print("\n".join(f"[{index}] : {dir}" for index, dir in enumerate(dirs, start=1)))
                    else:
                        print("НИЧЕГО НЕ ОТСЛЕЖИВАЕТСЯ")  

                case ["status", id]:
                    dirs, error = get_dirs(id)
                    if error:
                        print(error)
                    else:
                        for dir in dirs:
                            repo = Repository(dir)
                            status = repo.get_status()
                            total_changes = sum(len(v) for v in status.values())
                            print(f"{dir} :" )
                            if  total_changes != 0:
                                added = status["added"]
                                deleted =  status["deleted"]
                                modified = status["modified"]
                                i= 1
                                if len(added) != 0:
                                    print(Fore.GREEN + "    ДОБАВЛЕНО :")
                                    for v in added:
                                        print(f"        [{i}] : {v}")
                                        i += 1
                                if len(deleted) != 0:
                                    print(Fore . RED + "    УДАЛЕНО :")
                                    for v in (deleted):
                                        print(f"        [{i}] : {v}")
                                        i += 1
                                if len(modified) != 0:
                                    print(Fore.YELLOW + "   ИЗМЕНЕНО :")
                                    for v in modified:
                                        print(f"        [{i}] : {v}")
                                        i += 1
                            else:
                                print("    БЕЗ ИЗМЕНЕНИЙ")

                case ["commit", id, text]:
                    dir, error = manager.get_dir(id)
                    if error:
                        print(error)
                    else:
                        repo = Repository(dir)
                        repo.commit(text)


                case _:
                    print(Fore.RED + "НЕ КОМАНДА")     

        for dir in manager.directories:
            repo = Repository(dir)
            if not repo.is_exist():
                manager.deinit(dir)
                print(Fore.RED + f"РЕПОЗИТОРИЙ УДАЛЁН ВРУЧНУЮ : {dir}")
                
        time.sleep(0.1)


if __name__ == "__main__":
    main()