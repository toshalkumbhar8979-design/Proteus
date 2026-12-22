# SPDX-License-Identifier: MIT
FROM proteus-test:local
RUN apt-get update && apt-get install -y --no-install-recommends fonts-dejavu-core fonts-liberation2 && rm -rf /var/lib/apt/lists/*
RUN pip install --no-cache-dir Pillow==11.3.0
CMD ["bash", "scripts/demo.sh"]
