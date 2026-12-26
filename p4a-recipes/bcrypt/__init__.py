from pythonforandroid.recipe import RustCompiledComponentsRecipe


class BcryptRecipe(RustCompiledComponentsRecipe):
    version = "5.1.0"
    url = "https://files.pythonhosted.org/packages/56/71/ec2b7986aa3de83aa66d64a7e7d151efef639fba5d731b6cb2001d141b3b/bcrypt-5.1.0.tar.gz"
    site_packages_name = "bcrypt"
    depends = ["setuptools"]


recipe = BcryptRecipe()
