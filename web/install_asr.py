"""Opt-in, one-time download of public model assets. No user data is sent."""
import hashlib
from pathlib import Path
import shutil
import tarfile
import tempfile
import urllib.request

NAME = 'sherpa-onnx-paraformer-zh-small-2024-03-09'
SHA256 = 'da92b3db5218c5be53aad53e57d1b6e63e7fc98a0e054fbdd6dbe18e9c6b1450'


def install():
    folder = Path(__file__).resolve().parents[1]/'.work'/'asr'
    folder.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(dir=folder) as temp:
        path = Path(temp)/'model.tar.bz2'
        with urllib.request.urlopen(
                f'https://github.com/k2-fsa/sherpa-onnx/releases/download/asr-models/{NAME}.tar.bz2',
                timeout=90) as src, path.open('wb') as dst:
            shutil.copyfileobj(src, dst)
        with path.open('rb') as src:
            if hashlib.file_digest(src, 'sha256').hexdigest() != SHA256:
                raise ValueError('模型摘要不符')
        with tarfile.open(path, mode='r:bz2') as archive:
            for filename in ('model.int8.onnx', 'tokens.txt'):
                member = archive.getmember(NAME+'/'+filename)
                if not member.isfile() or not 128 < member.size < 500_000_000:
                    raise ValueError('模型文件格式异常')
                out = Path(temp)/filename
                with archive.extractfile(member) as src, out.open('wb') as dst:
                    shutil.copyfileobj(src, dst)
                out.replace(folder/filename)


if __name__ == '__main__':
    install()
