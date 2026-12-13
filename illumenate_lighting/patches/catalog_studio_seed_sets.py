"""Seed the standard sets (speed PDR B4) from production: the most common driver lists, endcap
patterns, mounting sets, certifications, feed lengths and allowed options. Safe to run again."""


def execute():
	from illumenate_lighting.illumenate_lighting.catalog_studio.sets import seed

	seed()
