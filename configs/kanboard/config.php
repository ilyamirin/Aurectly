<?php

define('LOG_DRIVER', 'stderr');
define('MARKDOWN_ESCAPE_HTML', true);
define('HIDE_LOGIN_FORM', false);
define('DISABLE_LOGOUT', false);

define('REVERSE_PROXY_AUTH', true);
define('REVERSE_PROXY_USER_HEADER', 'REMOTE_USER');
define('REVERSE_PROXY_EMAIL_HEADER', 'REMOTE_EMAIL');
define('REVERSE_PROXY_FULLNAME_HEADER', 'REMOTE_NAME');
define('REVERSE_PROXY_DEFAULT_ADMIN', 'ilya');
define('REVERSE_PROXY_DEFAULT_DOMAIN', 'example.test');
define('TRUSTED_PROXY_NETWORKS', '172.16.0.0/12,10.0.0.0/8,192.168.0.0/16,127.0.0.1/32,::1/128');

define('API_AUTHENTICATION_TOKEN', getenv('KANBOARD_API_TOKEN') ?: 'local-development-token');

