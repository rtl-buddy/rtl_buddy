## Start with a model or testbench

Install `rtl-buddy-sch` for your own project. From the project root, run `rb hub start --serve-viewer` and use the browser's model or test picker. Add `--model NAME` to open a model at startup. With no unique match, the hub reports the candidates. Pass `--models-file PATH` to choose the file when names overlap. [Installation](https://rtl-buddy.github.io/rtl_buddy/latest/install/#external-tools-by-feature)

The hub caches views. Restart it after changing RTL. If a build fails, the hub reports the failure and leaves the requested view unavailable.
