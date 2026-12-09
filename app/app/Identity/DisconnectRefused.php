<?php

namespace App\Identity;

use RuntimeException;

/** A disconnect the guard refuses; the message is shown to the person as is. */
class DisconnectRefused extends RuntimeException
{
}
