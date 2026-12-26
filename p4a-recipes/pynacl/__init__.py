from pythonforandroid.recipe import PyProjectRecipe
import os


class PyNaCLRecipe(PyProjectRecipe):
    name = "pynacl"
    version = "1.6.2"
    url = "https://files.pythonhosted.org/packages/d9/9a/4019b524b03a13438637b11538c82781a5eda427394380381af8f04f467a/pynacl-1.6.2.tar.gz"

    depends = ["hostpython3", "six", "setuptools", "cffi", "libsodium"]
    call_hostpython_via_targetpython = False
    hostpython_prerequisites = ["cffi>=2.0.0"]

    def get_recipe_env(self, arch, **kwargs):
        env = super().get_recipe_env(arch, **kwargs)
        env["SODIUM_INSTALL"] = "system"

        libsodium_build_dir = self.get_recipe("libsodium", self.ctx).get_build_dir(arch.arch)
        env["CFLAGS"] += " -I{}".format(
            os.path.join(libsodium_build_dir, "src/libsodium/include")
        )

        for ldflag in [
            self.ctx.get_libs_dir(arch.arch),
            self.ctx.libs_dir,
            libsodium_build_dir,
        ]:
            env["LDFLAGS"] += " -L{}".format(ldflag)

        return env


recipe = PyNaCLRecipe()
