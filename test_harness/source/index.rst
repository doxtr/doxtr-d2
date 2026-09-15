doxtr-d2 Test Harness
=====================

This document exercises the ``doxtr-d2`` extension end to end. Building it to
HTML (and, where ``lualatex`` is available, to light and dark PDF) validates the
full render pipeline.

.. _harness-intro:

Introduction
------------

The sections below each isolate one feature so a broken build points at a
specific area.

.. toctree::
   :maxdepth: 1

   _test_cases/basic
   _test_cases/links
   _test_cases/multiboard
   _test_cases/styling
