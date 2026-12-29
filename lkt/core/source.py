import re
from pathlib import Path
from tempfile import TemporaryDirectory

import lkt.utils

from .version import LinuxVersion, MinToolVersion


class LinuxSourceTree:
    def __init__(self, folder: Path) -> None:
        self.folder = folder

        # Perform same check as Linux for clean source tree to catch early failures
        if (
            Path(self.folder, '.config').is_file()
            or Path(self.folder, 'include/config').is_dir()
            or list(self.folder.glob('arch/*/include/generated'))
        ):
            msg = f"Supplied Linux source ('{self.folder}') is not clean!"
            raise RuntimeError(msg)

        self.release: str = self._gen_release()
        self.version: LinuxVersion = LinuxVersion(version_string=self.release)

        self.commits: list[str] = []
        self.configs: list[str] = []

        self._cfi_y_config: str = ''

        # drm: Add CONFIG_DRM_WERROR
        # v6.8-rc6-1133-gf89632a9e5fa (Tue Mar 5 18:19:54 2024 +0200)
        # https://git.kernel.org/linus/f89632a9e5fa6c4787c14458cd42a9ef42025434
        self._add_config(
            'CONFIG_DRM_WERROR', ('drivers/gpu/drm/Kconfig.debug', 'drivers/gpu/drm/Kconfig')
        )

        # powerpc/64: Option to build big-endian with ELFv2 ABI
        # v6.1-rc2-115-g5017b4594672 (Fri Dec 2 17:54:07 2022 +1100)
        # https://git.kernel.org/linus/5017b45946722bdd20ac255c9ae7273b78d1f12e
        self._add_config('CONFIG_PPC64_BIG_ENDIAN_ELF_ABI_V2', 'arch/powerpc/Kconfig')

        # powerpc/pmac32: enable serial options by default in defconfig
        # v6.5-rc3-36-g0b5e06e9cb15 (Mon Aug 14 21:54:04 2023 +1000)
        # https://git.kernel.org/linus/0b5e06e9cb156e7e97bfb4e1ebf6acd62497eaf5
        self._add_commit(
            '0b5e06e9cb156e7e97bfb4e1ebf6acd62497eaf5',
            LinuxVersion(6, 6, 0),
            'CONFIG_SERIAL_PMACZILOG_CONSOLE=y',
            'arch/powerpc/configs/pmac32_defconfig',
        )

        # Makefile: Add loongarch target flag for Clang compilation
        # v6.4-21-g65eea6b44a5d (Thu Jun 29 20:58:43 2023 +0800)
        # https://git.kernel.org/linus/65eea6b44a5dd332c50390fdaeda7e197802c484
        self._add_commit(
            '65eea6b44a5dd332c50390fdaeda7e197802c484',
            LinuxVersion(6, 5, 0),
            'loongarch64-linux-gnusf',
            'scripts/Makefile.clang',
        )

    def _add_commit(
        self, commit: str, initial_version: LinuxVersion, regex: str, file_path: Path | str
    ) -> None:
        if self.version >= initial_version:
            self.commits.append(commit)
            return
        if not (file := Path(self.folder, file_path)).exists():
            return
        file_text = file.read_text(encoding='utf-8')
        if re.search(regex, file_text):
            self.commits.append(commit)

    def _add_config(self, config: str, paths: Path | str | tuple[Path | str, ...]) -> None:
        definition = config.replace('CONFIG_', 'config ')

        search_paths = paths if isinstance(paths, tuple) else (paths,)
        for search_path in search_paths:
            if not (file := Path(self.folder, search_path)).exists():
                continue
            if definition in file.read_text(encoding='utf-8'):
                self.configs.append(config)
                break

    def _gen_release(self) -> str:
        with TemporaryDirectory() as tempdir:
            (include_config := Path(tempdir, 'include/config')).mkdir(exist_ok=True, parents=True)
            Path(include_config, 'auto.conf').write_text(
                'CONFIG_LOCALVERSION_AUTO=y\n', encoding='utf-8'
            )
            (include_generated := Path(tempdir, 'include/generated')).mkdir(
                exist_ok=True, parents=True
            )
            Path(include_generated, 'autoconf.h').touch(exist_ok=True)

            base_make_cmd = ['make', '-C', self.folder, '-s', f"O={tempdir}"]
            setlocalver = Path(self.folder, 'scripts/setlocalversion')
            if 'KERNELVERSION is not set' in setlocalver.read_text(encoding='utf-8'):
                kernelrelease = lkt.utils.chronic([*base_make_cmd, 'kernelrelease']).stdout.strip()
            else:
                kernelrelease = [
                    lkt.utils.chronic([*base_make_cmd, 'kernelversion']).stdout.strip()
                ]
                setlocalver_cmd = [setlocalver, self.folder]
                kernelrelease.append(lkt.utils.chronic(setlocalver_cmd, cwd=tempdir).stdout.strip())

        return ''.join(kernelrelease)

    def arch_supports_kcfi(self, srcarch: str) -> bool:
        arch_kconfig_txt = Path(self.folder, 'arch', srcarch, 'Kconfig').read_text(encoding='utf-8')
        return 'select ARCH_SUPPORTS_CFI' in arch_kconfig_txt

    def dir_exists(self, rel_file: str | Path) -> bool:
        return Path(self.folder, rel_file).is_dir()

    # kcfi: Rename CONFIG_CFI_CLANG to CONFIG_CFI
    # v6.17-rc2-7-g23ef9d439769 (Wed Sep 24 14:29:14 2025 -0700)
    # https://git.kernel.org/linus/23ef9d439769d5f35353650e771c63d13824235b
    def get_cfi_y_config(self) -> str:
        if not self._cfi_y_config:
            arch_kconfig_txt = Path(self.folder, 'arch/Kconfig').read_text(encoding='utf-8')
            if match := re.search(
                r"config (CFI(?:_CLANG)?)$", arch_kconfig_txt, flags=re.MULTILINE
            ):
                self._cfi_y_config = f"CONFIG_{match.groups()[0]}=y"
            else:
                self._cfi_y_config = (
                    f"CONFIG_CFI{'' if self.version >= LinuxVersion(6, 18, 0) else '_CLANG'}=y"
                )
        return self._cfi_y_config

    def get_config_val(self, path: Path, config: str) -> str:
        config_file: Path = path if path.is_file() else Path(path, '.config')
        if not path.exists():
            msg = 'Could not find configuration?'
            raise FileNotFoundError(msg)
        scripts_config_cmd: lkt.utils.CmdList = [
            Path(self.folder, 'scripts/config'),
            '--file',
            config_file,
            '-k',
            '-s',
            config,
        ]
        return lkt.utils.chronic(scripts_config_cmd).stdout.strip()

    def get_min_llvm_ver(self, arch=None) -> MinToolVersion:
        return MinToolVersion(folder=self.folder, arch=arch, tool='llvm')

    def is_config_modular(self, *args) -> bool:
        return self.get_config_val(*args) == 'm'

    def is_config_set(self, *args) -> bool:
        return self.get_config_val(*args) not in {'', 'n', 'undef'}

    def path_exists(self, rel_file: str | Path) -> bool:
        return Path(self.folder, rel_file).exists()

    def read_text(self, rel_file: str | Path) -> str:
        if (file := Path(self.folder, rel_file)).exists():
            return file.read_text(encoding='utf-8')
        return ''

    def __str__(self) -> str:
        return f"Linux source version: {self.release}\nLinux source location: {self.folder}"

    def show(self) -> None:
        lkt.utils.header('Source information')
        print(str(self))
