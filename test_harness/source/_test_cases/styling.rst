Styling and layout
===================

Sketch look
------------

.. d2::
   :sketch:

   idea -> sketch -> polish

Layout engine
-------------

The ``elk`` layout engine (free) as an alternative to the default ``dagre``.

.. d2::
   :layout: elk

   a -> b
   a -> c
   b -> d
   c -> d

Alignment and width
-------------------

.. d2::
   :align: center
   :width: 60%

   centered -> narrow

Dark palette
------------

When ``doxtr-pdf-layout-core`` is installed and the build is a dark LaTeX build
(``-D doxtr_dark_mode=1``), this diagram is rendered with a custom
``theme-overrides`` block derived from the core's dark palette. In a light or
standalone build it renders normally.

.. d2::

   service -> database
   service -> cache
