"""配置：启用哪些规则、每个规则的选项默认是什么。内容写在 config.toml 里，说明见那个文件。"""
import pathlib, tomllib
from .rule import load, show_value

HERE = pathlib.Path(__file__).parent

class Config:
    """extra 是用户自己的目录（可以没有），里面的 config.toml 优先于自带的，*.maj 也优先于自带的同名文件。"""
    def __init__(self, extra=None):
        self.dirs = [p for p in (extra and pathlib.Path(extra), HERE / 'rules') if p]
        self.data = {}
        for p in (HERE / 'config.toml', extra and pathlib.Path(extra) / 'config.toml'):
            if p and p.exists(): self.merge(self.data, tomllib.loads(p.read_text('utf-8-sig')))
        self.cache = {}
        self.names = [n for n in self.data['enabled'] if n in self.data['rule']]
        self.default = self.data['default'] if self.data['default'] in self.names else self.names[0]
    @staticmethod
    def merge(a, b):
        for k, v in b.items():
            if isinstance(v, dict) and isinstance(a.get(k), dict): Config.merge(a[k], v)
            else: a[k] = v
    def file(self, name):
        f = self.data['rule'][name]['file'] + '.maj'
        return next((d / f for d in self.dirs if (d / f).exists()), self.dirs[-1] / f)
    def defaults(self, name): return dict(self.data['rule'][name].get('options', {}))
    def load(self, name, chosen=None):
        """按配置里的默认选项读规则，chosen 是这一场另外指定的 {选项名: 值}。"""
        opts = {**self.defaults(name), **(chosen or {})}
        key = name, tuple(sorted((k, show_value(v)) for k, v in opts.items()))
        if key not in self.cache: self.cache[key] = load(self.file(name), opts, self.dirs)
        return self.cache[key]
    def pause(self):
        p = self.data.get('pause', {}); return float(p.get('min', 0.3)), float(p.get('max', 0.8))
