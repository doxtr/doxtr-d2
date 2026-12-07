# Makefile for the doxtr-d2 test harness.
#
# Mirrors the theme-core harness layout. `make html` builds HTML; `make
# latexpdf` builds a light-mode PDF; `make latexpdf-dark` builds a dark-mode PDF
# (requires lualatex + doxtr-pdf-layout-core).

SPHINXBUILD ?= sphinx-build
SOURCEDIR    = source
BUILDDIR     = _build

.PHONY: help clean html latexpdf latexpdf-dark

help:
	@echo "Targets: html, latexpdf, latexpdf-dark, clean"

clean:
	rm -rf $(BUILDDIR)

html:
	$(SPHINXBUILD) -b html "$(SOURCEDIR)" "$(BUILDDIR)/html"

latexpdf:
	$(SPHINXBUILD) -b latex "$(SOURCEDIR)" "$(BUILDDIR)/latex"
	$(MAKE) -C "$(BUILDDIR)/latex" all-pdf

latexpdf-dark:
	$(SPHINXBUILD) -b latex -D doxtr_dark_mode=1 "$(SOURCEDIR)" "$(BUILDDIR)/latex-dark"
	$(MAKE) -C "$(BUILDDIR)/latex-dark" all-pdf
