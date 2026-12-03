Multi-board compositions
=========================

A multi-board D2 diagram (``layers`` / ``scenarios`` / ``steps``) renders
interactively by default in HTML (drill-down layers, scenario tabs, step
controls) while keeping ``_images/`` free of subdirectories. In static formats
(PDF, EPUB, Confluence), every board is expanded level-by-level (BFS) after
the overview so no detail is lost.

Interactive layers, scenarios, and steps (HTML default)
-------------------------------------------------------

.. d2::
   :caption: Interactive architecture drill-down, scenarios, and steps

   doxtr_shop: "doxtr shop" {
     link: layers.doxtr_shop
   }
   login: "login" {
     link: layers.login
   }
   doxtr_shop -> login: authenticates

   layers: {
     doxtr_shop: {
       frontend: "shop frontend service"
       backend: "shop backend service" {
         link: layers.backend_internals
       }
       db: "shop database" { shape: cylinder }
       frontend -> backend -> db
       layers: {
         backend_internals: "backend internals" {
           api -> queue -> worker
         }
       }
     }
     login: {
       keycloak: "keycloak"
       db: "database" { shape: cylinder }
       keycloak -> db
     }
   }
   scenarios: {
     outage: {
       login.style.stroke: "#C0392B"
     }
   }
   steps: {
     1: { doxtr_shop -> login: "1. redirect" }
     2: { login -> doxtr_shop: "2. token" }
   }

Animated SVG (explicit :animate_interval:)
------------------------------------------

.. d2::
   :animate_interval: 1200

   layers: {
     boot: {
       power -> post -> bootloader
     }
     run: {
       kernel -> userspace
     }
   }

Selected board via :target: (honored before interactive/animate)
----------------------------------------------------------------

An explicit ``:target:`` always renders just the selected board across every
builder.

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
