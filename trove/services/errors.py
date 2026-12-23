"""What can go wrong while a request is being fetched."""


class ServiceError(Exception):
    """Something the person using the UI should be told."""


class ServiceNotConnected(ServiceError):
    pass
