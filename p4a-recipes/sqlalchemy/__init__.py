from pythonforandroid.recipe import PyProjectRecipe


class SQLAlchemyRecipe(PyProjectRecipe):
    name = "sqlalchemy"
    version = "2.0.59"
    url = "https://files.pythonhosted.org/packages/d0/2e/03aca3be055ef5c6db0eb744afb3f232bab5fda3f831b19d8158d550b047/sqlalchemy-2.0.59.tar.gz"
    depends = ["setuptools"]


recipe = SQLAlchemyRecipe()
