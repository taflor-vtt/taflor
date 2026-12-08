The standalone image runs `tini` as its first process. The workers of a hypercorn that `taflor serve` restarted or that ended no longer stay behind as zombie processes in the container.
