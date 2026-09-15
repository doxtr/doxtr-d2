Multi-board compositions
=========================

A multi-board d2 diagram (``layers``/``scenarios``/``steps``) must always render
to a **single file** -- never a directory. In SVG the default policy animates
the boards; an explicit ``:target:`` selects one board and is honored *before*
the animate default. In PDF the first board (or a selected ``:target:``) is
shown.

Animated SVG (default policy)
-----------------------------

.. d2::

   layers: {
     boot: {
       power -> post -> bootloader
     }
     run: {
       kernel -> userspace
     }
   }

Selected board via :target: (honored before animate)
----------------------------------------------------

Under the default ``d2_multiboard_svg="animate"`` policy an explicit ``:target:``
still wins: this renders only the ``run`` board, not an animation.

.. d2::
   :target: layers.run

   layers: {
     boot: {
       power -> post
     }
     run: {
       kernel -> userspace
     }
   }
