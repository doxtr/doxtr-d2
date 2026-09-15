Basic diagrams
==============

Inline
------

An inline d2 script rendered from directive content.

.. d2::

   direction: right
   client -> server: request
   server -> client: response

From a file
-----------

The same diagram, loaded from a ``.d2`` file argument (mutually exclusive with
inline content).

.. d2:: ../diagrams/arch.d2

With a caption
--------------

A captioned diagram is wrapped in a ``figure`` with the caption below it.

.. d2::
   :caption: A *captioned* diagram with :ref:`a cross-reference <harness-intro>`.
   :name: fig-captioned

   a -> b -> c
