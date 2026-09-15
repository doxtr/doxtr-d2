Links in diagrams
=================

d2 ``link:`` fields may carry internal cross-references, ``xlink`` ids, and
arbitrary/custom-scheme URLs. The ``link:`` must be on its **own line**.

Internal cross-reference (:ref:)
--------------------------------

Resolves to a relative URI in HTML; dropped (label kept) on the PDF path.

.. d2::

   overview: {
     link: :ref:`harness-intro`
   }
   overview -> details

External URL
------------

A plain external URL passes through and becomes a clickable annotation in both
SVG and PDF.

.. d2::

   docs: {
     link: https://d2lang.com/
   }

Custom URI scheme
-----------------

A custom scheme (here ``obsidian://``) survives verbatim.

.. d2::

   note: {
     link: obsidian://open?vault=demo&file=arch
   }

xlink id
--------

Resolved via ``sphinxcontrib-xlink`` when installed; degrades to a warning +
dropped link otherwise (the build still succeeds).

.. d2::

   home: {
     link: :xlink:`d2-home`
   }
