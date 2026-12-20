import threading
import queue
import json
import ctypes
import shutil
import time
from datetime import datetime
from pathlib import Path
from colorama import Fore, init
init(autoreset=True)


class Repository:
    STORAGE_NAME = ".vcmini"

    def __init__(self, root_path):
        self.root = Path(root_path)
        self.storage_dir = self.root / self.STORAGE_NAME

    def _hide_on_windows(self):
        try:
            ctypes.windll.kernel32.SetFileAttributesW(str(self.storage_dir), 0x02)
        except AttributeError:
            pass

    def _dublicate(self, name):
        source = self.root
        destination = self.storage_dir / name

        shutil.copytree(
            src=source,
            dst=destination,
            ignore=shutil.ignore_patterns(self.STORAGE_NAME),
            dirs_exist_ok=True
        )

    def has_repo(self):
        return self.storage_dir.is_dir()     

    def has_old_versions(self):      
        return any(self.storage_dir.iterdir()) and self.has_repo()

    def init_storage(self):
        if not self.storage_dir.exists():
            self.storage_dir.mkdir()
            self._hide_on_windows()

    def backup(self):
        self._dublicate("backups\\" + str(datetime.now().strftime("backup-%Y%m%dT%H%M%S")))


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
        found_repo = repo.has_repo()
        found_versions = repo.has_old_versions()
        repo.init_storage()

        self.directories.append(path)
        self._save()

        if found_versions:
            return Fore.GREEN + "ДОБАВЛЕНО , ОБНАРУЖЕНЫ СТАРЫЕ ВЕРСИИ"
        elif found_repo:
            return Fore.GREEN + "ДОБАВЛЕНО , ОБНАРУЖЕН ПУСТОЙ РЕПОЗИТОРИЙ"

        return Fore.GREEN + "ДОБАВЛЕНО"

    def deinit(self, id):
        dir, error = self.get_dir(id)
        if not dir:
            return error

        repo = Repository(dir)
        shutil.rmtree(repo.storage_dir)
        self.directories.remove(dir)
        self._save()
        return Fore.RED + f"УДАЛЕНО : {str(dir)}"
             

def read_commands(cmd_queue):
    while True:
        cmd = input().lower().strip()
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

    while True:
        while not command_queue.empty():
            cmd = command_queue.get()
            parts = cmd.split(maxsplit=1)

            match parts:
                case ["stop"]:
                    return
                
                case ["list"]:
                    dirs = manager.directories
                    print("\n".join(f"[{index}]: {dir}" for index, dir in enumerate(dirs, start=1)))      

                case ["init", directory]:
                    result = manager.init(directory)
                    print(result)

                case ["deinit", id]:
                    result = manager.deinit(id)
                    print(result)

                case ["backup", id]:
                    dir, error = manager.get_dir(id)

                    if dir:
                        repo = Repository(dir)
                        repo.backup()
                        print(Fore.GREEN + f"БЭКАП : {str(dir)}")
                    else:
                        print(error)

                case _:
                    print(Fore.RED + "НЕ КОМАНДА")
            

        for dir in manager.directories:
            repo = Repository(dir)

        
        time.sleep(0.1)


if __name__ == "__main__":
    main()
