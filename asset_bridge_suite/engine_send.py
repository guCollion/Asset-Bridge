"""New UE and Godot exports. Approval applies to one on-disk snapshot only."""
from pathlib import Path
from . import unity_edit as files
from .fbx_info import Structure, require


def check_scene(root, path, bindings):
    for project, other in bindings:
        if Path(project) == root and Path(other).name.casefold() == path.name.casefold():
            raise ValueError("当前场景在此项目已有同名绑定，请同步原模型或换名：" + str(other))


class Existing(ValueError):
    def __init__(self, path, engine, extras):
        self.path = files.local(path)
        self.engine = engine
        self.checksum = files.digest(path)
        self.textures = files.images(path)
        self.extras = {p: self.stamp(p) for p in extras}
        Structure(path)
        super().__init__("已有同名模型，需确认覆盖：" + str(path))

    @staticmethod
    def stamp(path):
        files.local(path)
        return files.digest(path) if path.exists() else None

    def verify(self):
        require(self.stamp(self.path) == self.checksum and files.images(self.path) == self.textures
                and all(self.stamp(p) == value for p, value in self.extras.items()),
                "确认后文件发生变化，请重新发送")

    def backup(self, staged):
        Structure(staged)
        self.verify()
        folder = files.backup(self.path, self.checksum, self.textures, '', self.engine)
        for path, value in self.extras.items():
            if value:
                files.safe_copy(path, folder/path.name, value)
        self.verify()


def confirm_existing(path, engine, extras, confirm):
    proposal = Existing(path, engine, extras)
    if confirm is None:
        raise proposal
    if not confirm(proposal):
        raise ValueError("已取消覆盖，原文件未修改")
    proposal.verify()
    return proposal
