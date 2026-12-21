# Copyright(C) Facebook, Inc. and its affiliates.
from os import environ
from os.path import join
from shlex import quote

from benchmark.utils import PathMaker
from benchmark.adversary import adversary_environment


class CommandMaker:

    @staticmethod
    def cleanup():
        return (
            f'rm -r .db-* ; rm .*.json ; mkdir -p {PathMaker.results_path()}'
        )

    @staticmethod
    def clean_logs():
        return f'rm -r {PathMaker.logs_path()} ; mkdir -p {PathMaker.logs_path()}'

    @staticmethod
    def compile():
        # remote.py invokes cargo from <repo>/node, while the benchmark
        # aliases expect binaries under <repo>/target/release.
        return 'cargo build --locked --target-dir ../target --quiet --release --features benchmark'

    @staticmethod
    def generate_key(filename):
        assert isinstance(filename, str)
        return f'./node generate_keys --filename {filename}'

    @staticmethod
    def run_primary(keys, committee, store, parameters, debug=False, faults=0,
                    adversary_config=None):
        assert isinstance(keys, str)
        assert isinstance(committee, str)
        assert isinstance(parameters, str)
        assert isinstance(debug, bool)
        v = '-vvv' if debug else '-vv'
        # Explicitly forward the opt-in filter to remote primary processes too.
        trace = 'RUST_LOG=info,orca_latency=debug ' if environ.get('ORCA_LATENCY_TRACE') == '1' else ''
        if adversary_config is not None:
            return (f'{adversary_environment(adversary_config)}{trace}'
                    f'./node {v} run --keys {keys} --committee {committee} '
                    f'--store {store} --parameters {parameters} primary')
        return (f'{trace}./node {v} run --keys {keys} --committee {committee} '
                f'--store {store} --parameters {parameters} primary')

    @staticmethod
    def run_worker(keys, committee, store, parameters, id, debug=False):
        assert isinstance(keys, str)
        assert isinstance(committee, str)
        assert isinstance(parameters, str)
        assert isinstance(debug, bool)
        v = '-vvv' if debug else '-vv'
        return (f'./node {v} run --keys {keys} --committee {committee} '
                f'--store {store} --parameters {parameters} worker --id {id}')

    @staticmethod
    def run_client(address, size, rate, nodes, silence_schedule='', silence_slot_ms=0,
                   start_plan=None):
        assert isinstance(address, str)
        assert isinstance(size, int) and size > 0
        assert isinstance(rate, int) and rate >= 0
        assert isinstance(nodes, list)
        assert all(isinstance(x, str) for x in nodes)
        assert isinstance(silence_schedule, str)
        assert all(value in {'0', '1'} for value in silence_schedule)
        assert isinstance(silence_slot_ms, int) and silence_slot_ms >= 0
        nodes = f'--nodes {" ".join(nodes)}' if nodes else ''
        silence = (
            f'--silence-schedule {silence_schedule} '
            f'--silence-slot-ms {silence_slot_ms}'
            if silence_schedule else ''
        )
        clock = f'--start-plan {quote(start_plan)}' if start_plan else ''
        return (f'./benchmark_client {address} --size {size} --rate {rate} '
                f'{silence} {clock} {nodes}')

    @staticmethod
    def kill():
        return 'tmux kill-server'

    @staticmethod
    def alias_binaries(origin):
        assert isinstance(origin, str)
        node, client = join(origin, 'node'), join(origin, 'benchmark_client')
        return f'rm node ; rm benchmark_client ; ln -s {node} . ; ln -s {client} .'
