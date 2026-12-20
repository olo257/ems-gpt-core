FROM python:3.13-alpine AS cython-builder
ARG BUILD_CYTHON=1
WORKDIR /build
COPY planner_dispatch_service.py planner_soc_service.py planner_validation_service.py planner_backend_fingerprint.py ./
COPY build/planner_cython.py build/planner_cython_v2.py build/planner_dense_driver_v2.py build/planner_dense_kernel_v2.pyx build/planner_dense_params_v2.h ./build/
# Compilation tools remain in this stage. An explicitly Python-only image is
# supported; unexpected compiler failures fail the build rather than hiding them.
RUN mkdir -p /compiled && if [ "$BUILD_CYTHON" = "1" ]; then \
        apk add --no-cache build-base && \
        pip install --no-cache-dir Cython==3.1.6 setuptools==80.9.0 && \
        python build/planner_cython.py --output /compiled && \
        python build/planner_cython_v2.py --output /compiled; \
    elif [ "$BUILD_CYTHON" != "0" ]; then exit 1; fi

FROM python:3.13-alpine
WORKDIR /app
RUN apk add --no-cache mariadb-client
RUN pip install --no-cache-dir PyMySQL==1.1.2
COPY *.py /app/
COPY --from=cython-builder /compiled/ /app/
COPY webui.html /app/webui.html
COPY icon.png /app/icon.png
COPY run.sh /run.sh
RUN chmod 0755 /run.sh && mkdir -p /data
EXPOSE 8099
CMD ["/run.sh"]
