import wrapt
from wolf.app.response import Response, FileWrapperResponse


@wrapt.decorator
def json(
        wrapped, instance, args, kwargs
) -> Response | FileWrapperResponse:
    request = args[0]
    content = wrapped(*args, **kwargs)

    if isinstance(content, (Response, FileWrapperResponse)):
        return content

    if not isinstance(content, (dict, list)):
        raise TypeError(f"Unable to render type: {type(content)}.")

    return request.response_cls.to_json(body=content)
