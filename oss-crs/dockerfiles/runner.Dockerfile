ARG base_runner_image=gcr.io/oss-fuzz-base/base-runner:latest
FROM ${base_runner_image}

COPY --from=libcrs . /libCRS
RUN /libCRS/install.sh

COPY seedgen/ /opt/seedgen/
ENTRYPOINT ["/opt/seedgen/run.sh"]
