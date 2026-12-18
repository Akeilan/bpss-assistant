import sys

if "--headless" in sys.argv[1:]:            # a Kodi box: no screen, set up from the web page
    from .headless import main
    sys.exit(main([a for a in sys.argv[1:] if a != "--headless"]))

from .app import main

sys.exit(main())
