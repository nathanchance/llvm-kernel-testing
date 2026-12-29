from ..core.env import EnvInfo
from ..core.job import TestJob
from ..core.matrix import ArchMatrix
from ..core.source import LinuxSourceTree

KERNEL_ARCH = 'hexagon'
CLANG_TARGET = 'hexagon-linux-musl'


class HexagonMatrix(ArchMatrix):
    def __init__(
        self,
        lst: LinuxSourceTree,
        env_info: EnvInfo,
        targets: list[str],
        only_boot_testing: bool = False,
        **kwargs,
    ) -> None:
        super().__init__(lst, env_info, targets, CLANG_TARGET, '', only_boot_testing, **kwargs)

    def _generate_jobs(self) -> list[TestJob]:
        jobs: list[TestJob] = []

        if 'def' in self.targets:
            jobs += [
                TestJob(
                    arch=KERNEL_ARCH,
                    configs=['defconfig'],
                    skip_build_reason='only testing boot' if self.only_boot_testing else '',
                ),
            ]

        if self.only_boot_testing:
            return jobs

        if 'other' in self.targets:
            job = TestJob(arch=KERNEL_ARCH, configs=['allmodconfig'])
            # https://github.com/llvm/llvm-project/issues/80185#issuecomment-2187294487
            if self.env_info.clang.version[0] == 19:
                job.configs.append('CONFIG_FORTIFY_KUNIT_TEST=n')
            jobs.append(job)

        return jobs
