.PHONY: check lint test build
check lint test build:
	python3 -m compileall -q addons
	python3 -c 'import ast,pathlib; m=ast.literal_eval(pathlib.Path("addons/boteco_base/__manifest__.py").read_text()); assert m["version"].startswith("20.0."); assert m["depends"] == ["pos_restaurant"]'
