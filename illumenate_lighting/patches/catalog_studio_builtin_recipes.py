"""Load the Catalog Builder's starter library and minimal examples as built-in Studio recipes."""


def execute():
	from illumenate_lighting.illumenate_lighting.catalog_studio.recipes import sync_builtin

	sync_builtin()
